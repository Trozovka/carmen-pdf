from app import output_paths


def test_known_documents_folder_returns_none_on_non_windows():
    # This suite only runs on Linux/WSL dev machines -- confirms the
    # graceful fallback path itself, not the real Windows API call.
    assert output_paths._known_documents_folder() is None


def test_get_output_dir_creates_folder_under_documents(monkeypatch, tmp_path):
    fake_home = tmp_path / "fakehome"
    fake_home.mkdir()
    monkeypatch.setattr(output_paths.Path, "home", lambda: fake_home)

    out_dir = output_paths.get_output_dir()

    assert out_dir == fake_home / "Documents" / "Simple PDF Editor Output"
    assert out_dir.is_dir()


def test_get_output_dir_does_not_clear_existing_contents(monkeypatch, tmp_path):
    fake_home = tmp_path / "fakehome"
    fake_home.mkdir()
    monkeypatch.setattr(output_paths.Path, "home", lambda: fake_home)

    out_dir = output_paths.get_output_dir()
    (out_dir / "already_here.pdf").write_bytes(b"existing")

    out_dir_again = output_paths.get_output_dir()

    assert (out_dir_again / "already_here.pdf").is_file()


def test_resolve_collision_returns_filename_itself_when_free(tmp_path):
    result = output_paths.resolve_collision(tmp_path, "report.pdf")
    assert result == tmp_path / "report.pdf"


def test_resolve_collision_increments_suffix_when_taken(tmp_path):
    (tmp_path / "report.pdf").write_bytes(b"existing")

    result = output_paths.resolve_collision(tmp_path, "report.pdf")

    assert result == tmp_path / "report (1).pdf"


def test_resolve_collision_increments_past_multiple_existing(tmp_path):
    (tmp_path / "report.pdf").write_bytes(b"1")
    (tmp_path / "report (1).pdf").write_bytes(b"2")
    (tmp_path / "report (2).pdf").write_bytes(b"3")

    result = output_paths.resolve_collision(tmp_path, "report.pdf")

    assert result == tmp_path / "report (3).pdf"


def test_resolve_collision_preserves_extension(tmp_path):
    (tmp_path / "a.b.pdf").write_bytes(b"existing")
    result = output_paths.resolve_collision(tmp_path, "a.b.pdf")
    assert result == tmp_path / "a.b (1).pdf"
