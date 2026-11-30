# Developer Notes

## Installation

For development, the recommended approach is to use Podman:

## Running OpenHAB in Podman

A docker-compose file is provided for running both OpenHAB and the MCP server in containers using podman-compose.
Run the following command to start the containers:

Remote mode exposes both transports on one port. Use `MCP_MODE=remote` and connect to `http://HOST:PORT/mcp` (Streamable HTTP) or `http://HOST:PORT/sse` (SSE).

```bash
# Using podman-compose directly
podman-compose up -d

# Using Make
make dev-env
```

The OpenAPI spec for OpenHAB is available at: <http://localhost:18080/rest/spec>

The MCP server will be available at port 8081 and will automatically connect to the OpenHAB instance.

## Development Commands

For development, the following Podman-based commands are available:

```bash
# Build the Podman image
make docker-build

# Run the Podman container
make docker-run

# Stop the Podman container
make docker-stop

# Run both OpenHAB and MCP server using podman-compose
make dev-env
```

The Podman container is configured to use environment variables for connecting to the OpenHAB instance. These can be set in the docker-compose.yml file or passed directly to the podman run command.

## Development Workflow

1. Build the Podman image using `make docker-build`
2. Start the OpenHAB container using `podman-compose up -d` or `make dev-env`
3. Configure your environment variables in the docker-compose.yml file
4. Run the MCP server using `make docker-run`
5. Test your changes

## Cleaning Up

To clean up development artifacts:

```bash
make clean
```

## Releasing a feature

Start the PR title with `feat:` (or `feat(scope):`) for every user-facing feature.
In that same PR, bump the minor version in `pyproject.toml`, reset the patch to
zero, run `uv lock`, and replace `RELEASE.md` with a short description of
what users can do and any migration steps. For example, the first feature
after v0.5.0 is v0.6.0. A standalone fix can ship as a patch release.
Use a conventional title for other PRs too (for example, `fix:`, `docs:`, or
`ci:`). Documentation and internal maintenance can keep the current version
and notes.

Merge after CI checks the version, release notes, lockfile, and tests. When the version
bump reaches `main`, CI tags the merged commit, publishes the tested
multi-platform image at `ghcr.io/tdeckers/openhab-mcp:vX.Y.Z`, and copies
the notes into a GitHub Release with a link to that exact image and a pull command. Replace the notes again for the next release.
To recover an interrupted publication, rerun the original push workflow.
