#!/usr/bin/env bash
# Deploy Monivahti to Azure Container Apps. Meant for Azure Cloud Shell (Bash), which already
# has the az CLI and is signed in: portal.azure.com -> the >_ icon at the top -> Bash.
#
#   bash deploy/azure.sh setup     first time (or again after an interruption): everything
#   bash deploy/azure.sh update    point both at the image CI built from the latest main
#   bash deploy/azure.sh secrets   change the database URL, keys or tokens
#   bash deploy/azure.sh run       start the job once now (instead of waiting for the schedule)
#   bash deploy/azure.sh status    the dashboard's address and the job's latest runs
#   bash deploy/azure.sh regions   the regions your subscription is allowed to use
#
# What it creates:
#   - a Container Apps job that runs `python -m monivahti run` on SCHEDULE (UTC)
#   - a Container App serving the dashboard over HTTPS; it scales to zero when unused
#     (both on the Consumption plan, which has a monthly free grant)
#   - unless you give a DATABASE_URL: an Azure Database for PostgreSQL flexible server, size
#     B1MS (free for 12 months for new Azure customers: 750 hours a month, 32 GB)
# The image comes from ghcr.io, built by GitHub Actions.
#
# Secrets are asked for (input hidden) unless already set as environment variables:
#   DATABASE_URL        an existing database (e.g. Neon); Enter to create one in Azure
#   TELEGRAM_BOT_TOKEN  from @BotFather;  TELEGRAM_CHAT_ID from `monivahti telegram-setup`
#   GOOGLE_API_KEY      optional: only watches with the LLM extractor need it
#   MONIVAHTI_TOKEN     the dashboard's access token; made up for you if empty
set -euo pipefail

RG=${RG:-monivahti}
# Poland Central: allowed for Azure for Students, and it had room for both the apps and the
# database when this was first deployed (Sweden Central was full; see `regions`).
LOCATION=${LOCATION:-polandcentral}
# The database can live in another region than the apps, if LOCATION has no capacity for it.
PG_LOCATION=${PG_LOCATION:-$LOCATION}
ENVIRONMENT=${ENVIRONMENT:-monivahti-env}
JOB=${JOB:-monivahti-run}
APP=${APP:-monivahti-dashboard}
REPO=${REPO:-onniytikka/monivahti}
IMAGE=ghcr.io/$REPO
# Every 15 minutes. (With Neon instead of Azure's database, don't go below ~10 minutes: Neon's
# free compute sleeps after 5 idle minutes, and frequent runs would use up its monthly hours.)
SCHEDULE=${SCHEDULE:-"*/15 * * * *"}

say() { printf '\n== %s\n' "$*"; }

latest_tag() {
  # The newest commit on main. CI pushes an image tagged with it once the tests pass.
  git ls-remote "https://github.com/$REPO" refs/heads/main | cut -c1-40
}

check_image() {
  # Container Apps pulls without credentials, so the package must be public.
  [[ -n ${SKIP_IMAGE_CHECK:-} ]] && return
  local tag=$1 token
  token=$(curl -fsS "https://ghcr.io/token?scope=repository:$REPO:pull" | sed -E 's/.*"token":"([^"]+)".*/\1/')
  # Every manifest type an image can have: a registry answers 404 for a type not accepted.
  if ! curl -fsS -o /dev/null -I -H "Authorization: Bearer $token" \
    -H "Accept: application/vnd.oci.image.manifest.v1+json" \
    -H "Accept: application/vnd.oci.image.index.v1+json" \
    -H "Accept: application/vnd.docker.distribution.manifest.v2+json" \
    -H "Accept: application/vnd.docker.distribution.manifest.list.v2+json" \
    "https://ghcr.io/v2/$REPO/manifests/$tag"; then
    echo "Can't pull $IMAGE:$tag without signing in. Either CI hasn't finished for that commit,"
    echo "or the package is private: on GitHub open your profile -> Packages -> monivahti ->"
    echo "Package settings -> Change visibility -> Public. Then run this again."
    echo "(If you're sure it's public and built, skip this check: SKIP_IMAGE_CHECK=1 bash $0 ...)"
    exit 1
  fi
}

prompt() {
  # prompt NAME TEXT [hidden]: ask for $NAME unless it's already set.
  local name=$1 text=$2
  [[ -n ${!name:-} ]] && return
  if [[ ${3:-} == hidden ]]; then
    read -rsp "$text: " "${name?}"
    echo
  else
    read -rp "$text: " "${name?}"
  fi
}

ask_secrets() {
  prompt DATABASE_URL "DATABASE_URL (Enter to create a PostgreSQL server in Azure)" hidden
  prompt TELEGRAM_BOT_TOKEN "TELEGRAM_BOT_TOKEN" hidden
  prompt TELEGRAM_CHAT_ID "TELEGRAM_CHAT_ID"
  prompt GOOGLE_API_KEY "GOOGLE_API_KEY (Enter to skip)" hidden
  prompt MONIVAHTI_TOKEN "MONIVAHTI_TOKEN (Enter to make one)" hidden
  if [[ -z $MONIVAHTI_TOKEN ]]; then
    MONIVAHTI_TOKEN=$(openssl rand -hex 24)
    NEW_TOKEN=1
  fi
  for name in TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID; do
    [[ -n ${!name} ]] || { echo "$name is required"; exit 1; }
  done
}

build_secrets() {
  # Stored as Container Apps secrets; the containers see them as environment variables, and
  # they never appear in the app's configuration or in this script's output.
  SECRETS=("database-url=$DATABASE_URL" "telegram-bot-token=$TELEGRAM_BOT_TOKEN"
    "telegram-chat-id=$TELEGRAM_CHAT_ID" "monivahti-token=$MONIVAHTI_TOKEN")
  ENV_VARS=("DATABASE_URL=secretref:database-url" "TELEGRAM_BOT_TOKEN=secretref:telegram-bot-token"
    "TELEGRAM_CHAT_ID=secretref:telegram-chat-id")
  if [[ -n $GOOGLE_API_KEY ]]; then
    SECRETS+=("google-api-key=$GOOGLE_API_KEY")
    ENV_VARS+=("GOOGLE_API_KEY=secretref:google-api-key")
  fi
}

create_database() {
  # Server names are global (they become <name>.postgres.database.azure.com), so add a piece
  # of the subscription ID to make it yours.
  local server=${PG_SERVER:-monivahti-pg-$(az account show --query id --output tsv | cut -c1-8)}
  local admin=monivahti password state
  # Azure wants three of: upper case, lower case, digits, symbols. Letters and digits only,
  # so the password needs no escaping in the URL.
  password="$(openssl rand -base64 30 | tr -dc 'A-Za-z0-9' | cut -c1-28)Aa1"
  if state=$(az postgres flexible-server show --resource-group "$RG" --name "$server" \
    --query state --output tsv 2>/dev/null); then
    # Left from an earlier, interrupted setup. Azure keeps creating a server even when the
    # shell disconnects, so wait for it; its password was never saved, so set a new one.
    say "PostgreSQL server $server exists ($state); waiting until it's ready"
    until [[ $state == Ready ]]; do
      sleep 20
      state=$(az postgres flexible-server show --resource-group "$RG" --name "$server" \
        --query state --output tsv)
      echo "  $state"
    done
    az postgres flexible-server update --resource-group "$RG" --name "$server" \
      --admin-password "$password" --output none
  else
    say "PostgreSQL flexible server $server (B1MS; this takes 5-10 minutes)"
    # --public-access 0.0.0.0 lets in connections from Azure services only (the Container
    # Apps have no fixed address without a paid virtual network); TLS is required and the
    # password is random. Burstable B1MS, 32 GB, version 17: the free size. (Burstable has no
    # high availability, so no flag for it; option names for that differ between CLI versions.)
    az postgres flexible-server create --resource-group "$RG" --name "$server" \
      --location "$PG_LOCATION" --tier Burstable --sku-name Standard_B1ms --storage-size 32 \
      --version 17 \
      --admin-user "$admin" --admin-password "$password" --public-access 0.0.0.0 \
      --yes --output none
  fi
  if ! az postgres flexible-server db show --resource-group "$RG" --server-name "$server" \
    --name monivahti --output none 2>/dev/null; then
    az postgres flexible-server db create --resource-group "$RG" --server-name "$server" \
      --name monivahti --output none
  fi
  DATABASE_URL="postgresql://$admin:$password@$server.postgres.database.azure.com:5432/monivahti?sslmode=require"
}

show_new_token() {
  if [[ -n ${NEW_TOKEN:-} ]]; then
    echo
    echo "Dashboard token (shown once; keep it in your password manager):"
    echo "  $MONIVAHTI_TOKEN"
  fi
}

exists() {
  # exists containerapp env|job|app: is it there already (from an earlier, interrupted run)?
  local name
  case $2 in
    env) name=$ENVIRONMENT ;;
    job) name=$JOB ;;
    app) name=$APP ;;
  esac
  case $2 in
    env) az containerapp env show --name "$name" --resource-group "$RG" --output none 2>/dev/null ;;
    job) az containerapp job show --name "$name" --resource-group "$RG" --output none 2>/dev/null ;;
    app) az containerapp show --name "$name" --resource-group "$RG" --output none 2>/dev/null ;;
  esac
}

setup() {
  # Safe to run again after an interruption: whatever already exists is reused or updated.
  local tag=${TAG:-$(latest_tag)}
  check_image "$tag"
  ask_secrets

  say "Azure tools and providers"
  az extension add --name containerapp --upgrade --only-show-errors -y
  az provider register --namespace Microsoft.App --wait
  az provider register --namespace Microsoft.OperationalInsights --wait
  az provider register --namespace Microsoft.DBforPostgreSQL --wait

  say "Resource group $RG in $LOCATION"
  # Azure for Students allows only some regions. If this fails with a policy error, rerun with
  # one it lists, e.g. LOCATION=swedencentral bash deploy/azure.sh setup
  # A group only records a location; what's in it can be in other regions. So an existing
  # group (from an earlier try in another region) is kept as it is.
  if [[ $(az group exists --name "$RG") == true ]]; then
    echo "  already there"
  else
    az group create --name "$RG" --location "$LOCATION" --output none
  fi

  [[ -n $DATABASE_URL ]] || create_database
  build_secrets

  say "Container Apps environment"
  # Named explicitly: without --environment-mode, Azure now makes an "express" environment,
  # which can't run jobs. WorkloadProfiles with its Consumption profile is the standard kind,
  # still billed per use with the monthly free grant.
  local mode
  mode=$(az containerapp env show --name "$ENVIRONMENT" --resource-group "$RG" \
    --query properties.environmentMode --output tsv 2>/dev/null || true)
  if [[ $mode == Express ]]; then
    echo "  an express environment from an earlier try (it can't run jobs): replacing it"
    az containerapp env delete --name "$ENVIRONMENT" --resource-group "$RG" --yes --output none
    mode=
  fi
  if [[ -n $mode ]]; then
    echo "  already there ($mode)"
  else
    # One logs workspace, reused on reruns, wherever it was first made: logs can live in
    # another region than the apps.
    say "Log Analytics workspace for the logs"
    if az monitor log-analytics workspace show --resource-group "$RG" \
      --workspace-name monivahti-logs --output none 2>/dev/null; then
      echo "  already there"
    else
      az monitor log-analytics workspace create --resource-group "$RG" \
        --workspace-name monivahti-logs --location "$LOCATION" --output none
    fi
    local logs_id logs_key
    logs_id=$(az monitor log-analytics workspace show --resource-group "$RG" \
      --workspace-name monivahti-logs --query customerId --output tsv)
    logs_key=$(az monitor log-analytics workspace get-shared-keys --resource-group "$RG" \
      --workspace-name monivahti-logs --query primarySharedKey --output tsv)
    az containerapp env create --name "$ENVIRONMENT" --resource-group "$RG" \
      --location "$LOCATION" --environment-mode WorkloadProfiles \
      --logs-workspace-id "$logs_id" --logs-workspace-key "$logs_key" --output none
  fi

  say "Scheduled job $JOB: $SCHEDULE (UTC)"
  if exists containerapp job; then
    echo "  already there: updating its image and secrets"
    az containerapp job secret set --name "$JOB" --resource-group "$RG" \
      --secrets "${SECRETS[@]}" --output none
    az containerapp job update --name "$JOB" --resource-group "$RG" --image "$IMAGE:$tag" \
      --set-env-vars "${ENV_VARS[@]}" MONIVAHTI_COMMAND=run --output none
  else
    # No retries: a retried run could send the same Telegram message twice; the next
    # scheduled run picks up anything a failed one missed. The timeout keeps runs apart.
    az containerapp job create --name "$JOB" --resource-group "$RG" \
      --environment "$ENVIRONMENT" --trigger-type Schedule --cron-expression "$SCHEDULE" \
      --replica-timeout 600 --replica-retry-limit 0 --parallelism 1 \
      --replica-completion-count 1 --image "$IMAGE:$tag" --cpu 0.25 --memory 0.5Gi \
      --workload-profile-name Consumption \
      --secrets "${SECRETS[@]}" --env-vars "${ENV_VARS[@]}" MONIVAHTI_COMMAND=run \
      --output none
  fi

  say "Dashboard $APP"
  if exists containerapp app; then
    echo "  already there: updating its image and secrets"
    az containerapp secret set --name "$APP" --resource-group "$RG" \
      --secrets "${SECRETS[@]}" --output none
    az containerapp update --name "$APP" --resource-group "$RG" --image "$IMAGE:$tag" \
      --set-env-vars "${ENV_VARS[@]}" "MONIVAHTI_TOKEN=secretref:monivahti-token" \
      MONIVAHTI_COMMAND=serve MONIVAHTI_HOST=0.0.0.0 \
      --revision-suffix "s$(date +%s)" --output none
  else
    az containerapp create --name "$APP" --resource-group "$RG" \
      --environment "$ENVIRONMENT" --image "$IMAGE:$tag" --cpu 0.25 --memory 0.5Gi \
      --workload-profile-name Consumption \
      --min-replicas 0 --max-replicas 1 --ingress external --target-port 8000 \
      --secrets "${SECRETS[@]}" \
      --env-vars "${ENV_VARS[@]}" "MONIVAHTI_TOKEN=secretref:monivahti-token" \
      MONIVAHTI_COMMAND=serve MONIVAHTI_HOST=0.0.0.0 \
      --output none
  fi

  status
  show_new_token
}

update() {
  local tag=${TAG:-$(latest_tag)}
  check_image "$tag"
  say "Updating the job and the dashboard to $IMAGE:$tag"
  az containerapp job update --name "$JOB" --resource-group "$RG" --image "$IMAGE:$tag" --output none
  az containerapp update --name "$APP" --resource-group "$RG" --image "$IMAGE:$tag" --output none
  echo "Done. The next scheduled run uses the new image."
}

secrets() {
  ask_secrets
  [[ -n $DATABASE_URL ]] || { echo "DATABASE_URL is required here (see the database's Connect page)"; exit 1; }
  build_secrets
  say "Replacing the secrets of the job and the dashboard"
  az containerapp job secret set --name "$JOB" --resource-group "$RG" --secrets "${SECRETS[@]}" --output none
  az containerapp job update --name "$JOB" --resource-group "$RG" --set-env-vars "${ENV_VARS[@]}" --output none
  az containerapp secret set --name "$APP" --resource-group "$RG" --secrets "${SECRETS[@]}" --output none
  # A new revision, so the running dashboard picks up the new values.
  az containerapp update --name "$APP" --resource-group "$RG" \
    --set-env-vars "${ENV_VARS[@]}" "MONIVAHTI_TOKEN=secretref:monivahti-token" \
    --revision-suffix "s$(date +%s)" --output none
  show_new_token
}

run_now() {
  az containerapp job start --name "$JOB" --resource-group "$RG" --output none
  echo "Started. See it with: bash deploy/azure.sh status (a run takes about a minute)."
}

status() {
  say "Dashboard"
  echo "https://$(az containerapp show --name "$APP" --resource-group "$RG" \
    --query properties.configuration.ingress.fqdn --output tsv)"
  say "Latest job runs"
  az containerapp job execution list --name "$JOB" --resource-group "$RG" \
    --query "[0:5].{started:properties.startTime, status:properties.status}" --output table
}

regions() {
  # The regions this subscription may use. Azure for Students limits them with a policy.
  az policy assignment list --query "[].parameters.listOfAllowedLocations.value" --output tsv |
    tr '\t' '\n' | sort -u
}

case ${1:-} in
  setup) setup ;;
  regions) regions ;;
  update) update ;;
  secrets) secrets ;;
  run) run_now ;;
  status) status ;;
  *) sed -n '2,10p' "$0"; exit 2 ;;
esac
