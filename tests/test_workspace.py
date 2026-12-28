"""Workspace endpoints tests — real file-backed notebook storage."""

import base64
import io

import pytest
from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import DatabricksError
from databricks.sdk.service.workspace import ImportFormat, Language

SAMPLE_SCRIPT = b"print('hello from minilake workspace test')\n"


@pytest.mark.crud
def test_workspace_import_and_export(workspace_client: WorkspaceClient):
    """Test: Import a notebook, then export it back and get identical bytes."""
    path = "/Shared/test_notebook.py"
    workspace_client.workspace.import_(
        path=path,
        content=base64.b64encode(SAMPLE_SCRIPT).decode("ascii"),
        format=ImportFormat.SOURCE,
        language=Language.PYTHON,
        overwrite=True,
    )

    exported = workspace_client.workspace.export(path=path)
    assert base64.b64decode(exported.content) == SAMPLE_SCRIPT

    print("✓ Workspace import/export round-trips real file content")


@pytest.mark.crud
def test_workspace_get_status(workspace_client: WorkspaceClient):
    """Test: get_status returns NOTEBOOK metadata for an imported file."""
    path = "/Shared/status_notebook.py"
    workspace_client.workspace.import_(
        path=path,
        content=base64.b64encode(SAMPLE_SCRIPT).decode("ascii"),
        format=ImportFormat.SOURCE,
        language=Language.PYTHON,
        overwrite=True,
    )

    status = workspace_client.workspace.get_status(path=path)
    assert status.path == path
    assert status.object_type.value == "NOTEBOOK"
    assert status.language.value == "PYTHON"

    print("✓ Workspace get_status returns real metadata")


@pytest.mark.crud
def test_workspace_list_directory(workspace_client: WorkspaceClient):
    """Test: list returns imported files under a directory."""
    workspace_client.workspace.mkdirs(path="/Shared/listdir")
    path = "/Shared/listdir/script.py"
    workspace_client.workspace.import_(
        path=path,
        content=base64.b64encode(SAMPLE_SCRIPT).decode("ascii"),
        format=ImportFormat.SOURCE,
        language=Language.PYTHON,
        overwrite=True,
    )

    objects = list(workspace_client.workspace.list(path="/Shared/listdir"))
    names = [o.path for o in objects]
    assert path in names

    print("✓ Workspace list shows real imported file")


@pytest.mark.crud
def test_workspace_mkdirs_and_delete(workspace_client: WorkspaceClient):
    """Test: mkdirs creates a real directory, delete removes it."""
    workspace_client.workspace.mkdirs(path="/Shared/to_delete")
    status = workspace_client.workspace.get_status(path="/Shared/to_delete")
    assert status.object_type.value == "DIRECTORY"

    workspace_client.workspace.delete(path="/Shared/to_delete", recursive=True)

    with pytest.raises(Exception):
        workspace_client.workspace.get_status(path="/Shared/to_delete")

    print("✓ Workspace mkdirs/delete works for real")


@pytest.mark.workflow
def test_workspace_deleted_directory_can_be_reused_for_notebook(workspace_client: WorkspaceClient):
    path = "/Shared/replaced_directory.py"
    workspace_client.workspace.mkdirs(path=path)
    old_directory = workspace_client.workspace.get_status(path=path)
    workspace_client.workspace.delete(path=path, recursive=True)

    workspace_client.workspace.import_(
        path=path,
        content=base64.b64encode(SAMPLE_SCRIPT).decode("ascii"),
        format=ImportFormat.SOURCE,
        language=Language.PYTHON,
        overwrite=True,
    )

    status = workspace_client.workspace.get_status(path=path)
    assert status.object_type.value == "NOTEBOOK"
    assert status.object_id != old_directory.object_id
    assert status.created_at is not None
    assert base64.b64decode(workspace_client.workspace.export(path=path).content) == SAMPLE_SCRIPT


@pytest.mark.error
def test_workspace_notebook_import_does_not_replace_directory(workspace_client: WorkspaceClient):
    path = "/Shared/not_a_notebook_directory"
    workspace_client.workspace.mkdirs(path=path)
    before = workspace_client.workspace.get_status(path=path)

    with pytest.raises(DatabricksError) as error:
        workspace_client.workspace.import_(
            path=path,
            content=base64.b64encode(SAMPLE_SCRIPT).decode("ascii"),
            format=ImportFormat.SOURCE,
            language=Language.PYTHON,
            overwrite=False,
        )

    assert error.value.error_code == "RESOURCE_ALREADY_EXISTS"
    after = workspace_client.workspace.get_status(path=path)
    assert after.object_type.value == "DIRECTORY"
    assert after.object_id == before.object_id
    assert list(workspace_client.workspace.list(path=path)) == []


@pytest.mark.error
def test_workspace_export_nonexistent_fails(workspace_client: WorkspaceClient):
    """Test: Exporting a nonexistent path raises an error."""
    with pytest.raises(Exception):
        workspace_client.workspace.export(path="/Shared/does_not_exist.py")

    print("✓ Workspace export of nonexistent path raises error")


@pytest.mark.crud
def test_workspace_import_auto_format_treated_as_source(workspace_client: WorkspaceClient):
    """Test: AUTO format is accepted (aliased to SOURCE), not rejected as unimplemented.

    The VS Code extension's "New Notebook"/"New File" actions always send
    format=AUTO, never SOURCE explicitly.
    """
    path = "/Shared/auto_format_notebook.py"
    workspace_client.workspace.import_(
        path=path,
        content=base64.b64encode(SAMPLE_SCRIPT).decode("ascii"),
        format=ImportFormat.AUTO,
        overwrite=True,
    )

    exported = workspace_client.workspace.export(path=path)
    assert base64.b64decode(exported.content) == SAMPLE_SCRIPT

    print("✓ AUTO import format is accepted like SOURCE")


@pytest.mark.error
def test_workspace_import_non_source_format_not_implemented(workspace_client: WorkspaceClient):
    """Test: Importing with a non-SOURCE format returns 501 (only SOURCE is emulated)."""
    with pytest.raises(Exception):
        workspace_client.workspace.import_(
            path="/Shared/dbc_notebook",
            content=base64.b64encode(b"fake dbc content").decode("ascii"),
            format=ImportFormat.DBC,
            overwrite=True,
        )

    print("✓ Non-SOURCE import format returns 501")


@pytest.mark.crud
@pytest.mark.parametrize("fmt", [ImportFormat.AUTO, ImportFormat.SOURCE])
def test_workspace_upload_and_download_round_trip(workspace_client: WorkspaceClient, fmt: ImportFormat):
    """`workspace.upload()` sends multipart/form-data, not JSON; it must work too (#114)."""
    path = f"/Shared/uploaded_{fmt.value.lower()}.py"

    workspace_client.workspace.upload(path, io.BytesIO(SAMPLE_SCRIPT), format=fmt, overwrite=True)

    with workspace_client.workspace.download(path) as downloaded:
        assert downloaded.read() == SAMPLE_SCRIPT
    assert workspace_client.workspace.get_status(path).path == path


@pytest.mark.crud
def test_workspace_upload_overwrite_replaces_content(workspace_client: WorkspaceClient):
    path = "/Shared/uploaded_overwrite.py"
    workspace_client.workspace.upload(path, io.BytesIO(b"print(1)\n"), format=ImportFormat.AUTO)

    workspace_client.workspace.upload(path, io.BytesIO(b"print(2)\n"), format=ImportFormat.AUTO, overwrite=True)

    with workspace_client.workspace.download(path) as downloaded:
        assert downloaded.read() == b"print(2)\n"


@pytest.mark.error
def test_workspace_upload_without_overwrite_rejects_existing_path(workspace_client: WorkspaceClient):
    path = "/Shared/uploaded_exists.py"
    workspace_client.workspace.upload(path, io.BytesIO(SAMPLE_SCRIPT), format=ImportFormat.AUTO)

    with pytest.raises(DatabricksError) as exc:
        workspace_client.workspace.upload(path, io.BytesIO(b"other"), format=ImportFormat.AUTO)

    assert exc.value.error_code == "RESOURCE_ALREADY_EXISTS"
    with workspace_client.workspace.download(path) as downloaded:
        assert downloaded.read() == SAMPLE_SCRIPT


@pytest.mark.error
def test_workspace_import_json_still_validates_body(workspace_client: WorkspaceClient):
    """The JSON path keeps rejecting a body without `path` with INVALID_PARAMETER_VALUE."""
    with pytest.raises(DatabricksError) as exc:
        workspace_client.api_client.do("POST", "/api/2.0/workspace/import", body={"content": ""})

    assert exc.value.error_code == "INVALID_PARAMETER_VALUE"
