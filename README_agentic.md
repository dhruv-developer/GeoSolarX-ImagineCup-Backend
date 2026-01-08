# GeoSolarX Backend — Agentic Workflow & Azure Deployment

This document explains how to run the new agentic workflow locally and deploy to Azure.

Required env vars (local and CI):
- `GROQ_API_KEY` — Groq API key (optional if using Azure OpenAI)
- `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_KEY`, `AZURE_OPENAI_DEPLOYMENT` — Azure OpenAI settings (optional)
- `DATA_DIR` — path to data directory (default: `data`)
- Azure deploy related (CI): `AZURE_CREDENTIALS`, `ACR_NAME`, `AZURE_RESOURCE_GROUP`, `AZURE_CONTAINER_APP`, `AZURE_LOCATION`, `AZURE_KEY_VAULT`

Local quickstart:

1. Create a virtualenv and install dependencies:
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r Backend/requirements.txt
```

2. Run a sample agent query via the CLI (non-agentic):
```bash
python Backend/agent_orchestrator.py --query "Find top solar-suitable sites" --bbox "-120.5,35.0,-119.5,36.0"
```

3. Run agentic mode (will ask LLM for missing params, with retries, metrics, optional human prompts and webhooks):
```bash
python Backend/agent_orchestrator.py --query "Find top solar-suitable sites" --bbox "-120.5,35.0,-119.5,36.0" --agentic --max-retries 3 --webhook-url "https://example.com/webhook" --human-in-loop
```

Docker build (local):

```bash
docker build -t geosolarx-backend:local -f Backend/Dockerfile .
docker run --rm -p 8000:8000 -e DATA_DIR=/app/data geosolarx-backend:local
```

Azure CI/CD (GitHub Actions):
- The repo includes an Azure Bicep template at `azure/bicep/main.bicep` and a deploy helper `azure/deploy.sh`.
- The GitHub Actions workflow `.github/workflows/azure-container-deploy.yml` will run the Bicep deploy step, then build/push the image to ACR and update the Container App.

Notes:
- Use Key Vault + managed identity in production to store secrets; the workflow expects `AZURE_CREDENTIALS` to be configured as a service principal JSON in repo secrets.
- `agent_orchestrator` now supports an agentic mode: it will ask the configured LLM for missing step parameters and save an `agent_trace.json` with the decisions.
