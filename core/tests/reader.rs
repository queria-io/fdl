use fdl_core::{requirement, select, validate_manifest, version, Expected, Release, Selector};
use sha2::{Digest, Sha256};

#[test]
fn dependency_grammar() {
    for invalid in [
        "1.2",
        ">= 1.0.0",
        "1.0.0 ",
        "1.0.0, <2.0.0",
        "^1.0.0, <2.0.0",
        "1.0.0-rc.1",
        "1.0.0+build",
        "9007199254740992.0.0",
    ] {
        assert!(requirement(invalid).is_err(), "{invalid}");
    }
    for (req, candidate, expected) in [
        ("1.0.0", "1.0.1", false),
        ("^0.0.1", "0.0.2", false),
        ("^0.1.0", "0.1.8", true),
        ("~1.2.0", "1.3.0", false),
        (">=1.0.0, <1.3.0", "1.2.1", true),
        ("*", "9007199254740991.0.0", true),
    ] {
        assert_eq!(
            requirement(req)
                .unwrap()
                .matches(&version(candidate).unwrap()),
            expected
        );
    }
}

#[test]
fn pin_survives_new_release_but_expired_release_is_unavailable() {
    let rows = [
        Release {
            number: "1.9.0",
            commit: "a",
            expired: false,
        },
        Release {
            number: "1.10.0",
            commit: "b",
            expired: false,
        },
        Release {
            number: "1.11.0",
            commit: "c",
            expired: true,
        },
    ];
    assert_eq!(select(&rows, Selector::Find("latest")), Ok(1));
    assert_eq!(
        select(&rows, Selector::Matching("^1.0.0", Some("1.9.0"))),
        Ok(0)
    );
    assert!(select(&rows, Selector::Find("c")).is_err());
    assert!(select(&rows, Selector::Matching("*", Some("1.11.0"))).is_err());
}

#[test]
fn verify_original_bytes_and_identity() {
    let raw = br#"{"resources":[],"name":"pkg","id":"ds","fdl:commit":"abc"}"#;
    let digest = format!("sha256:{:x}", Sha256::digest(raw));
    let expected = |id| {
        Some(Expected {
            digest: &digest,
            commit: "abc",
            id: Some(id),
            name: Some("pkg"),
        })
    };
    validate_manifest(raw, expected("ds")).unwrap();
    assert!(validate_manifest(raw, expected("other")).is_err());
    let mut changed = raw.to_vec();
    changed.push(b' ');
    assert_eq!(
        validate_manifest(&changed, expected("ds")),
        Err("SHA-256 mismatch")
    );
    assert!(validate_manifest(br#"{"resources":[{"type":"table","path":"x"}]}"#, None).is_err());
}
