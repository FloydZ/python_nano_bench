# Development

## Installing for Development

To install the program in such a way that it is still editable from the source
tree, run the following from the repo's base directory:

```bash
pip install --editable '.[dev]'
```

For more information, refer to
[Installing Packages](https://packaging.python.org/tutorials/installing-packages/).

## Run Tests and Lint
See the [Development section of the README](README.md#development).

## Uploading to PyPI

First, make sure all of the required tools are installed and up-to-date:

```bash
python -m pip install --upgrade build twine
```

Then build and upload the artifacts by running these commands from the repo's
base directory:

```bash
python -m build
python -m twine upload dist/*
```

For more information, refer to
[Packaging Projects](https://packaging.python.org/tutorials/packaging-projects/).
