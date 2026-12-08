# TAIP Live on Cloud Run

The Cloud Run image serves the React frontend and the FastAPI backend at the same HTTPS address. The browser uses the shared demo login. Gemini uses Google's API and GPT-OSS uses Groq. The third workspace uses Llama 3.3 70B on Cloudflare Workers AI when its credentials are configured. The two-key profile uses Gemma on Google.

## Project and secrets

Use an existing Google Cloud project linked to a billing account. Enable Cloud Run, Artifact Registry and Secret Manager. Create a Docker repository, a dedicated Cloud Run service account, and the following Secret Manager secrets. Grant that service account access to those secrets.

| Secret name | Runtime variable |
|---|---|
| `taip-access-token` | `TAIP_ACCESS_TOKEN` |
| `taip-gemini-api-key` | `GEMINI_API_KEY` |
| `taip-groq-api-key` | `GROQ_API_KEY` |

For a new deployment, generate a random URL-safe demo token of at least 43 characters. The browser username is `taip`. Pin deployed secrets to their version numbers. The example uses version `1`. Live extraction and generation use each provider account's allowance.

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
$models = 'GEMINI_MODEL=gemini-3.6-flash,GROQ_MODEL=openai/gpt-oss-120b,GEMMA_MODEL=gemma-4-26b-a4b-it'
gcloud run deploy taip --project $project --region $region --image $image `
  --service-account $serviceAccount --allow-unauthenticated `
  --min 0 --max 1 --concurrency 4 --cpu 1 --memory 512Mi --timeout 300 `
  --update-env-vars $models `
  --update-secrets 'TAIP_ACCESS_TOKEN=taip-access-token:1,GEMINI_API_KEY=taip-gemini-api-key:1,GROQ_API_KEY=taip-groq-api-key:1'
```

## Upgrade a service using Qwen

Deploy the new image to the existing service and region. Gemma uses the existing `GEMINI_API_KEY` binding. The third workspace reads quota settings in precedence order from `GEMMA_`, `QWEN_`, `OPENAI_`, then `OPENROUTER_`. Gemini and Gemma share the tighter limits configured for their Google credential. GPT-OSS keeps the previous effective Groq budget, including any tighter legacy third-workspace limits. [Cloud Run deployment flags](https://docs.cloud.google.com/sdk/gcloud/reference/run/deploy)

```powershell
gcloud run deploy taip --project $project --region $region --image $image `
  --remove-env-vars 'QWEN_MODEL,QWEN_JSON_SCHEMA,GEMINI_JSON_SCHEMA,GEMMA_JSON_SCHEMA' `
  --update-env-vars 'GEMINI_MODEL=gemini-3.6-flash,GEMMA_MODEL=gemma-4-26b-a4b-it'
```

Removing previous schema flags selects native structured output for Gemini 3.6 Flash and the inline schema for Gemma 4 26B A4B.

## Select Cloudflare Workers AI

Use the 32-character Cloudflare account ID and an API token authorized to run Workers AI on that account. Store the token as `taip-cloudflare-api-token` in Secret Manager, and grant the existing runtime service account `roles/secretmanager.secretAccessor` on that secret. Update the service with the actual account ID and pinned token version.

```powershell
$cloudflareAccountId = Read-Host 'Cloudflare account ID'
gcloud run deploy taip --project $project --region $region --image $image `
  --update-env-vars "CLOUDFLARE_ACCOUNT_ID=$cloudflareAccountId" `
  --update-secrets 'CLOUDFLARE_API_TOKEN=taip-cloudflare-api-token:1'
```

The `llama` workspace uses `@cf/meta/llama-3.3-70b-instruct-fp8-fast`. Use `LLAMA_REQUESTS_PER_MINUTE`, `LLAMA_REQUESTS_PER_DAY`, `LLAMA_TOKENS_PER_MINUTE`, `LLAMA_MAX_CONCURRENT` and `LLAMA_WARNING_FRACTION` to set its application limits. The `GEMMA_MODEL` setting can stay configured. To return to Gemma, remove both the Cloudflare token binding and the account ID from the next revision.

## Check the live application

Open the `run.app` URL and authenticate. Confirm that the interface reports Live AI, then test extraction, confirmation, generation and independent verification. Share the demo credential privately with the intended evaluator.

This demo profile uses one Python worker, an in-memory session repository and in-process provider limits. A cold start or replacement loses prior sessions. The default Cloud Run URL remains stable across revisions. Hosting and provider API usage follow separate quotas.
