#!/usr/bin/env bash
# Installs the tools for containers, Kubernetes and AWS on the development server, never on a laptop.
#
#   ./deploy/tools.sh                 everything
#   ./deploy/tools.sh kind kubectl    only these
#
# Needs no admin rights. Run it again after the server slept: it brings back only what is missing.
# Programs go to ~/.local/share/llm-gateway-tools, with links in ~/.local/bin.
#
# A new version: choose one that is at least 7 days old, and copy its checksum from the
# publisher's own list. Each checksum here was compared with that list on 2026-12-31.
set -euo pipefail
ONLY=("$@")

KIND=0.33.0
KUBECTL=1.37.4 # at most one minor version away from the cluster
HELM=4.3.3
TRIVY=0.77.0
COSIGN=3.1.7
TERRAFORM=1.17.3
PNPM=11.1.2 # the version and the hash of frontend/package.json
# ffmpeg.org publishes only source code and links to these builds. They delete daily builds
# after two weeks, but keep the last one of each month for longer.
FFMPEG_BUILD=autobuild-2026-11-30-12-45
FFMPEG=n9.1-7-gb19b76de55
# The digest fixes the content; the tag before it is only for people.
POSTGRES_IMAGE=postgres:18.7-bookworm@sha256:d010eedf02d9fddccef1645e12d6ea4154b2b412606e130bc2149740613fcbc0
POSTGRES_NAME=llm-gateway-test-postgres
POSTGRES_PORT=55432

BIN="$HOME/.local/bin"
STORE="$HOME/.local/share/llm-gateway-tools"

fail() {
  echo "tools.sh: $*" >&2
  exit 1
}

# wanted NAME: true if the caller named no tools, or this one
wanted() {
  [[ ${#ONLY[@]} -eq 0 || " ${ONLY[*]} " == *" $1 "* ]]
}

# install_tool NAME VERSION CHECKSUM ADDRESS PROGRAM
# PROGRAM is the path of the program inside the archive. Empty: the download is the program.
install_tool() {
  local name=$1 version=$2 checksum=$3 address=$4 program=$5
  local folder="$STORE/$name-$version" new file sum=sha256sum
  wanted "$name" || return 0

  if [[ ! -d $folder ]]; then
    echo "$name $version: downloading"
    new=$(mktemp -d "$STORE/new.XXXXXX")
    file="$new/download"
    curl --fail --silent --show-error --location --proto '=https' --retry 3 --output "$file" "$address"
    [[ ${#checksum} -eq 128 ]] && sum=sha512sum
    echo "$checksum  $file" | "$sum" --check --quiet || fail "$name: wrong checksum, not installed"
    case $address in
      *.zip) unzip -q "$file" -d "$new" && rm "$file" ;;
      *.tar.gz | *.tar.xz | *.tgz) tar -xf "$file" -C "$new" --no-same-owner && rm "$file" ;;
      *) mv "$file" "$new/$name" ;;
    esac
    chmod +x "$new/${program:-$name}"
    chmod 755 "$new"
    mv "$new" "$folder" # last step, so a stopped run never leaves half a tool behind
  fi

  [[ -L $BIN/$name || ! -e $BIN/$name ]] || fail "$BIN/$name exists and is not ours"
  ln -sfn "$folder/${program:-$name}" "$BIN/$name"
}

# A server for our tests only: no password, so it listens on this machine's own address only.
start_postgres() {
  local running
  running=$(docker inspect --format '{{.State.Running}} {{.Config.Image}}' "$POSTGRES_NAME" 2>/dev/null || true)
  if [[ $running != "true $POSTGRES_IMAGE" ]]; then
    echo "postgres: starting"
    docker rm --force --volumes "$POSTGRES_NAME" >/dev/null 2>&1 || true
    docker run --detach --quiet --name "$POSTGRES_NAME" \
      --publish "127.0.0.1:$POSTGRES_PORT:5432" \
      --env POSTGRES_HOST_AUTH_METHOD=trust \
      "$POSTGRES_IMAGE" >/dev/null
  fi
  # Asks over the network: the first, temporary start of the image answers only inside.
  for _ in $(seq 60); do
    docker exec "$POSTGRES_NAME" pg_isready --quiet --host 127.0.0.1 && return
    sleep 1
  done
  docker logs --tail 20 "$POSTGRES_NAME" >&2
  fail "postgres does not answer"
}

[[ $(uname -sm) == "Linux x86_64" ]] || fail "only for the development server (Linux, amd64)"
for needed in curl tar xz unzip docker node; do
  command -v "$needed" >/dev/null || fail "$needed is missing"
done
mkdir -p "$BIN" "$STORE"
trap 'rm -rf "$STORE"/new.*' EXIT

install_tool kind "$KIND" aee6151561422756b764a4ae28e7f44cda5af5a9eead3cc9985112b1de8d8e0d \
  "https://github.com/kubernetes-sigs/kind/releases/download/v$KIND/kind-linux-amd64" ""
install_tool kubectl "$KUBECTL" dbb78632a3ce9f64c5dbe98bf4200d3063ef67f806745cdf95caf0e1497f4ca8 \
  "https://dl.k8s.io/release/v$KUBECTL/bin/linux/amd64/kubectl" ""
install_tool helm "$HELM" 6cdf79e68da335e67f615c89c9ff090ff4733dbfef5ee8fd5f93ffbdd7460656 \
  "https://get.helm.sh/helm-v$HELM-linux-amd64.tar.gz" linux-amd64/helm
install_tool trivy "$TRIVY" c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6 \
  "https://github.com/aquasecurity/trivy/releases/download/v$TRIVY/trivy_${TRIVY}_Linux-64bit.tar.gz" trivy
install_tool cosign "$COSIGN" 51c91de4d1a42872db0067b48518175e8cb08f6c1d53c21bdc8cb1c552f53afe \
  "https://github.com/sigstore/cosign/releases/download/v$COSIGN/cosign-linux-amd64" ""
install_tool terraform "$TERRAFORM" c020da3e2b9e6ab1484119034bfe4233aa2b1669fc10e2455edded020ccd0510 \
  "https://releases.hashicorp.com/terraform/$TERRAFORM/terraform_${TERRAFORM}_linux_amd64.zip" terraform
install_tool pnpm "$PNPM" \
  415a1cc25974731e75455c1468371be74c5aa5fb7621b50d4056d222451609f11412f23fd602e6169f1e060466641f798597e1be961a10688836a67b16569499 \
  "https://registry.npmjs.org/pnpm/-/pnpm-$PNPM.tgz" package/bin/pnpm.mjs
install_tool ffmpeg "$FFMPEG" 1baa4ab43583a6c9882e7c7e61ed3bf16f8f09254c9a4265d616c30fe1fdf173 \
  "https://github.com/BtbN/FFmpeg-Builds/releases/download/$FFMPEG_BUILD/ffmpeg-$FFMPEG-linux64-gpl-9.1.tar.xz" \
  "ffmpeg-$FFMPEG-linux64-gpl-9.1/bin/ffmpeg"
echo "The tools are ready"
if wanted postgres; then
  start_postgres
  echo "Postgres for the tests:"
  echo "  POSTGRES_SERVER=postgresql://postgres@127.0.0.1:$POSTGRES_PORT/postgres make test"
fi
if [[ ":$PATH:" != *":$BIN:"* ]]; then
  echo "Put the tools on your PATH first:"
  echo "  export PATH=\"\$HOME/.local/bin:\$PATH\""
fi
