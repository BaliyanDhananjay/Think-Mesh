from app.services.auth_service import hash_password, verify_password


def test_password_verification_accepts_only_the_matching_password():
    stored = hash_password("valid-test-passphrase")
    assert verify_password(stored, "valid-test-passphrase")
    assert not verify_password(stored, "another-passphrase")


def test_unknown_account_and_corrupt_hash_are_rejected_not_raised():
    assert not verify_password(None, "valid-test-passphrase")
    assert not verify_password("not-an-argon2-hash", "valid-test-passphrase")
