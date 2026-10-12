#!/bin/bash

# exit immediately if a command exits with a non-zero status
set -e

# Set variables
export GCP_PROJECT="ac215-l3d-labs" # CHANGE TO YOUR PROJECT ID
export GOOGLE_APPLICATION_CREDENTIALS="/secrets/ac215-l3d-labs-better-bettor.json"
export IMAGE_NAME="bb-odds-pipeline"



# Run all containers
docker compose run --rm $IMAGE_NAME
