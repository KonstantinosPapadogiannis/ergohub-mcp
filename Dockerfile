FROM python:3.11-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir . && useradd -r mcp
USER mcp
ENV MCP_HOST=0.0.0.0 MCP_PORT=8765
EXPOSE 8765
CMD ["ergohub-mcp", "--http"]
