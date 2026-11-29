# Use a Python image with Python 3.12
FROM python:3.12-slim

# Set the working directory in the container
WORKDIR /app

COPY --from=ghcr.io/astral-sh/uv:0.6.11 /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock README.md __init__.py models.py openhab_client.py openhab_mcp_server.py thing_credentials.py ./
ENV PATH="/app/.venv/bin:$PATH"

# Build the runtime with the same locked dependencies exercised by CI.
RUN uv sync --locked --no-dev --no-editable \
    && MCP_MODE=remote python -c "from openhab_mcp_server import _build_remote_app; _build_remote_app()"

# Set environment variables with defaults that can be overridden at runtime
ENV OPENHAB_URL=http://openhab:8080
ENV OPENHAB_API_TOKEN=""
ENV OPENHAB_USERNAME=""
ENV OPENHAB_PASSWORD=""

# Run the MCP server when the container launches
CMD ["python", "openhab_mcp_server.py"]
