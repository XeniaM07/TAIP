# TAIP Live on Cloud Run

The Cloud Run image serves the React frontend and the FastAPI backend at the same HTTPS address. The browser uses the shared demo login. Gemini, Groq and OpenAI receive real requests through the Python adapters.

## Project and secrets

Use an existing Google Cloud project linked to a billing account. Enable Cloud Run, Artifact Registry and Secret Manager. Create a Docker repository, a dedicated Cloud Run service account, and the following Secret Manager secrets. Grant that service account access to those secrets.

| Secret name | Runtime variable |
|---|---|
| `taip-access-token` | `TAIP_ACCESS_TOKEN` |
| `taip-gemini-api-key` | `GEMINI_API_KEY` |
| `taip-groq-api-key` | `GROQ_API_KEY` |
| `taip-openai-api-key` | `OPENAI_API_KEY` |

For a new deployment, generate a random URL-safe demo token of at least 43 characters. The browser username is `taip`. Pin deployed secrets to their version numbers. The example uses version `1`. The direct OpenAI API uses `gpt-6-luna` in the example. Live extraction and generation incur charges according to each provider account.

## Build the image

Authenticate the Google Cloud CLI, then replace the project, region and repository with the deployment's values.

```powershell
$project = '<project-id>'
$region = 'us-central1'
$repo = '<artifact-registry-repository>'
$image = "${region}-docker.pkg.dev/$project/$repo/taip:demo"

gcloud auth configure-docker "${region}-docker.pkg.dev"
docker build -f deployment/cloud-run.Dockerfile -t $image .
docker push $image
```

## Deploy a new service

The example permits unauthenticated invocation at Google's HTTPS ingress. The TAIP application requires the demo login for both pages and API calls.

```powershell
$serviceAccount = '<runtime-service-account-email>'
$models = 'GEMINI_MODEL=gemini-3.5-flash-lite,GROQ_MODEL=openai/gpt-oss-120b,OPENAI_MODEL=gpt-6-luna'
gcloud run deploy taip --project $project --region $region --image $image `
  --service-account $serviceAccount --allow-unauthenticated `
  --min 0 --max 1 --concurrency 4 --cpu 1 --memory 512Mi --timeout 300 `
  --update-env-vars $models `
  --update-secrets 'TAIP_ACCESS_TOKEN=taip-access-token:1,GEMINI_API_KEY=taip-gemini-api-key:1,GROQ_API_KEY=taip-groq-api-key:1,OPENAI_API_KEY=taip-openai-api-key:1'
```

## Upgrade a service using OpenRouter

Grant the existing runtime service account access to the direct OpenAI secret. Deploy the new image to the existing service and region with the actual pinned OpenAI secret version. The command preserves the service's other credentials, model choices and limits. Existing third-provider quota settings with the `OPENROUTER_` prefix apply until the corresponding `OPENAI_` limits are set. [Cloud Run deployment flags](https://docs.cloud.google.com/sdk/gcloud/reference/run/deploy)

```powershell
gcloud run deploy taip --project $project --region $region --image $image `
  --remove-env-vars 'OPENROUTER_MODEL,OPENROUTER_JSON_SCHEMA' `
  --update-env-vars OPENAI_MODEL=gpt-6-luna `
  --remove-secrets OPENROUTER_API_KEY `
  --update-secrets 'OPENAI_API_KEY=taip-openai-api-key:1'
```

## Check the live application

Open the `run.app` URL and authenticate. Confirm that the interface reports Live AI, then test extraction, confirmation, generation and independent verification. Share the demo credential privately with the intended evaluator.

This demo profile uses one Python worker, an in-memory session repository and in-process provider limits. A cold start or replacement loses prior sessions. The default Cloud Run URL remains stable across revisions. Hosting and provider API usage follow separate quotas.
