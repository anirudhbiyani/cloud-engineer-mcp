#!/bin/sh
# Cloud CLIs write token caches and refreshed credentials into their config
# directories. Credentials are mounted read-only under /host, so work on
# writable copies inside the container; the host files are never modified.
set -e
for dir in .aws .azure .config/gcloud; do
    if [ -d "/host/$dir" ]; then
        rm -rf "${HOME:?}/$dir"
        mkdir -p "$(dirname "$HOME/$dir")"
        cp -a "/host/$dir" "$HOME/$dir"
        chmod -R u+w "$HOME/$dir"
    fi
done
exec python -m cloud_engineer_mcp "$@"
