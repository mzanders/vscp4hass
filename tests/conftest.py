"""Make this repository importable as custom_components.vscp for HA tests."""
import pathlib
import shutil
import tempfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture(scope='session')
def _components_dir():
    base = pathlib.Path(tempfile.mkdtemp(prefix='vscp4hass-test-'))
    (base / 'vscp').symlink_to(ROOT)
    yield str(base)
    shutil.rmtree(base)


@pytest.fixture
def auto_enable_custom_integrations(hass, enable_custom_integrations, _components_dir):
    # the hass fixture imports custom_components from the harness's own test
    # config: add a directory that holds this repository as 'vscp'
    import custom_components
    if _components_dir not in custom_components.__path__:
        custom_components.__path__.append(_components_dir)
    yield
