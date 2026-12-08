# TAIP Live on Cloud Run

The Cloud Run image serves the React frontend and the FastAPI backend at the same HTTPS address. The browser uses the shared demo login. Gemini, Groq and OpenRouter receive real requests through the Python adapters.

## Project and secrets

Use an existing Google Cloud project linked to a billing account. Enable Cloud Run, Artifact Registry and Secret Manager. Create a Docker repository, a dedicated Cloud Run service account, and the following Secret Manager secrets. Grant that service account access to those secrets.

| Secret name | Runtime variable |
|---|---|
| `taip-access-token` | `TAIP_ACCESS_TOKEN` |
| `taip-gemini-api-key` | `GEMINI_API_KEY` |
| `taip-groq-api-key` | `GROQ_API_KEY` |
| `taip-openrouter-api-key` | `OPENROUTER_API_KEY` |

Generate a random URL-safe demo token of at least 43 characters. The browser username is `taip`. Pin deployed secrets to their version numbers. The example uses version `1`. Set the three model IDs to models available to the provider accounts. For a no-inference-cost demo, choose an OpenRouter `:free` model that supports JSON object output and check all three account quotas.

## Build and deploy

Run after authenticating the Google Cloud CLI and configuring Docker for the Artifact Registry host. Replace the values in angle brackets. The example permits unauthenticated invocation at Google's HTTPS ingress. The TAIP application requires the demo login for both pages and API calls.

```powershell
$project = '<project-id>'
$region = 'us-central1'
$repo = '<artifact-registry-repository>'
$serviceAccount = '<runtime-service-account-email>'
$models = 'GEMINI_MODEL=<gemini-model>,GROQ_MODEL=<groq-model>,OPENROUTER_MODEL=<openrouter-model>'
$image = "${region}-docker.pkg.dev/$project/$repo/taip:demo"

gcloud auth configure-docker "${region}-docker.pkg.dev"
docker build -f deployment/cloud-run.Dockerfile -t $image .
docker push $image

gcloud run deploy taip --project $project --region $region --image $image `
  --service-account $serviceAccount --allow-unauthenticated `
  --min 0 --max 1 --concurrency 4 --cpu 1 --memory 512Mi --timeout 300 `
  --set-env-vars $models `
  --set-secrets 'TAIP_ACCESS_TOKEN=taip-access-token:1,GEMINI_API_KEY=taip-gemini-api-key:1,GROQ_API_KEY=taip-groq-api-key:1,OPENROUTER_API_KEY=taip-openrouter-api-key:1'
```

Open the `run.app` URL and authenticate. Confirm that the interface reports Live AI, then test extraction, confirmation, generation and independent verification. Share the demo credential privately with the intended evaluator.

This demo profile uses one Python worker, an in-memory session repository and in-process provider limits. A cold start or replacement loses prior sessions. The default Cloud Run URL remains stable across revisions. Hosting and provider API usage follow separate quotas.
