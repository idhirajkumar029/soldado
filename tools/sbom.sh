#!/bin/sh
# Generate a CycloneDX SBOM (JSON) of soldado's runtime dependencies.
#
# Dev-only: the generator, cyclonedx-bom, comes with the dev extras
#   pip install -e '.[dev]'
# and is never a runtime dependency. The SBOM is built from requirements-lock.txt (the exact
# runtime closure), not from the active environment, so dev tools are not listed in it.
#
# Usage: tools/sbom.sh [output file]     (default: sbom.cdx.json)
# This script does not sign the SBOM or create tags: the maintainer does that.
set -eu

here=$(cd "$(dirname "$0")/.." && pwd)
out=${1:-sbom.cdx.json}

if ! python -c "import cyclonedx_py" 2>/dev/null; then
  echo "cyclonedx-bom is not installed: pip install -e '.[dev]'" >&2
  exit 1
fi

# The lock file lists the runtime closure first, then a "# Dev closure" section: keep only the
# runtime part.
runtime=$(mktemp)
trap 'rm -f "$runtime"' EXIT
sed '/^# Dev closure/,$d' "$here/requirements-lock.txt" > "$runtime"

python -m cyclonedx_py requirements "$runtime" \
  --output-format JSON --output-reproducible --output-file "$out"
echo "written: $out"
