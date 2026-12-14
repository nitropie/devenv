#!/usr/bin/env bash

error_found=0

for file in "$@"; do
    if ! yq eval 'has("sops")' "$file" 2>/dev/null | grep -q true; then
        echo "error: '$file' missing 'sops' key"
        error_found=1
    fi
done

exit $error_found