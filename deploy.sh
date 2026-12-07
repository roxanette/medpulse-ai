#!/usr/bin/env bash
# One-command deploy to Google Cloud Run (builds from source with Cloud Build).
# Usage: ./deploy.sh <gcp-project-id> [region]
set -euo pipefail
PROJECT="${1:?usage: ./deploy.sh <gcp-project-id> [region]}"
REGION="${2:-asia-south1}"
gcloud config set project "$PROJECT"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com
gcloud run deploy medpulse-ai \
  --source . \
  --region "$REGION" \
  --allow-unauthenticated \
  --max-instances 1 \
  --memory 512Mi \
  --cpu 1 \
  --port 8080
# Optional: enable Gemini-written explanations (the app works fully without it)
#   gcloud run services update medpulse-ai --region "$REGION" --set-env-vars GEMINI_API_KEY=...
echo "Deployed. Copy the 'Service URL' above into the Hack2Skill 'Deployed Link' field."
