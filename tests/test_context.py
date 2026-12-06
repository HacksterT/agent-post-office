from postoffice import context


def test_identity_repr_leaves_out_the_token_hash():
    token_hash = "ab" * 32
    identity = context.Identity("claude_code", "repo-a", token_hash, "internal")
    for shown in (repr(identity), str(identity)):
        assert token_hash not in shown
        assert token_hash[:8] not in shown
    assert "box_id='claude_code'" in repr(identity)
    assert "repo_id='repo-a'" in repr(identity)
    assert identity.token_hash == token_hash
