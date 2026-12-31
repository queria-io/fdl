//! Credentials for S3 stores. A push can take longer than temporary ones last,
//! so those from the AWS configuration are replaced before they expire.

use crate::store::environment;
use anyhow::{Context as _, Result};
use reqsign_aws_v4::{Credential, DefaultCredentialProvider, ProcessCredentialProvider};
use reqsign_command_execute_tokio::TokioCommandExecute;
use reqsign_core::{Context, OsEnv, ProvideCredential, SigningCredential};
use reqsign_file_read_tokio::TokioFileRead;
use reqsign_http_send_reqwest::ReqwestHttpSend;
use std::sync::LazyLock;
use tokio::sync::Mutex;

static CURRENT: Mutex<Option<Credential>> = Mutex::const_new(None);

static CONFIGURED: LazyLock<(Context, DefaultCredentialProvider)> = LazyLock::new(|| {
    let context = Context::new()
        .with_env(OsEnv)
        .with_file_read(TokioFileRead)
        .with_command_execute(TokioCommandExecute)
        .with_http_send(ReqwestHttpSend::default());
    // Outside Amazon EC2, its metadata service only keeps the user waiting.
    let provider = DefaultCredentialProvider::builder().no_env().no_imds();
    (context, provider.build())
});

/// The keys in the environment, or else those of the AWS configuration.
pub async fn current() -> Result<Credential> {
    if let Ok(key) = environment("AWS_ACCESS_KEY_ID") {
        return Ok(Credential {
            access_key_id: key,
            secret_access_key: environment("AWS_SECRET_ACCESS_KEY")?,
            session_token: environment("AWS_SESSION_TOKEN").ok(),
            expires_in: None,
        });
    }
    let mut current = CURRENT.lock().await;
    if let Some(credential) = current.as_ref().filter(|c| c.is_valid()) {
        return Ok(credential.clone());
    }
    let (context, provider) = &*CONFIGURED;
    let found = match provider.provide_credential(context).await {
        Ok(None) => {
            // The provider goes on without a command that fails. This one says why.
            ProcessCredentialProvider::new()
                .provide_credential(context)
                .await
                .context("credential_process of the AWS configuration failed")?
        }
        found => found.context("cannot get credentials from the AWS configuration")?,
    };
    let found = found.context(
        "no credentials for the S3 store: set AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY, or a profile in the AWS configuration",
    )?;
    *current = Some(found.clone());
    Ok(found)
}

/// Gives requests to the store the current credentials.
#[derive(Debug)]
pub struct Current;

impl ProvideCredential for Current {
    type Credential = Credential;

    async fn provide_credential(&self, _: &Context) -> reqsign_core::Result<Option<Credential>> {
        let found = current().await;
        found
            .map(Some)
            .map_err(|e| reqsign_core::Error::credential_invalid(format!("{e:#}")).with_source(e))
    }
}
