#!/usr/bin/env bash
# First-login setup for the runtime Pod. Run on the Pod as root, from any directory:
#   bash /workspace/pod-setup.sh <git-commit-sha>
# Idempotent: safe to re-run. Installs tmux and uv, creates the code and data roots,
# clones this repo at the given commit, and installs the Python environment.
# It never downloads data and never needs the Hugging Face token.
set -euo pipefail

REPO_SSH="git@github.com:JessSanChen/wildchat-labeling.git"
CODE_ROOT=/workspace/code
DATA_ROOT=/workspace/restricted/wildchat
# The persistent copy lives on the volume; the volume ignores permission bits (everything
# reads as 0666), so SSH refuses to load a key from it. The script copies the key to the
# container disk with 0600 on every run (the container disk is wiped on restart).
DEPLOY_KEY_STORE=/workspace/.ssh/wildchat_deploy_key
DEPLOY_KEY=/root/.ssh/wildchat_deploy_key
COMMIT="${1:-}"

if [[ -z "$COMMIT" ]]; then
  echo "usage: bash /workspace/pod-setup.sh <git-commit-sha>" >&2
  exit 2
fi

echo "== 1/6 system packages (tmux, git, rsync)"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq tmux git rsync htop > /dev/null

echo "== 2/6 uv (Python project manager), installed to ~/.local/bin"
if ! command -v uv > /dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
export PATH="$HOME/.local/bin:$PATH"
grep -q 'local/bin' ~/.bashrc || echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc
uv --version

echo "== 3/6 directory roots on the persistent volume"
mkdir -p "$CODE_ROOT" "$DATA_ROOT/runs" /workspace/.ssh
# Note: the volume filesystem ignores mode bits; separation of code and data is by path, not permission.
# Env vars read by preflight. Kept in a file on the volume, sourced by ~/.bashrc.
REV=462d2dc4d4189436bc0d54313b4fd925f1fe93eb
if [[ ! -f /workspace/wildchat.env ]]; then
  cat > /workspace/wildchat.env <<ENV
export WC_DATA_ROOT=$DATA_ROOT
export WC_SOURCE_REVISION=$REV
export WC_VLLM_URL=http://127.0.0.1:8000/v1
export HF_HOME=/workspace/hf-cache
export WC_FAMILY_SALT=$(openssl rand -hex 16)   # generated once; never committed
ENV
fi
export WILDCHAT_DATA_ROOT=$DATA_ROOT
export WILDCHAT_CODE_ROOT=$CODE_ROOT/wildchat-labeling
export HF_HOME=/workspace/hf-cache
export VLLM_BASE_URL=http://127.0.0.1:8000/v1
ENV
grep -q 'wildchat.env' ~/.bashrc || echo 'source /workspace/wildchat.env' >> ~/.bashrc
# shellcheck disable=SC1091
source /workspace/wildchat.env

echo "== 4/6 read-only deploy key for cloning the private repo"
if [[ ! -f "$DEPLOY_KEY_STORE" ]]; then
  ssh-keygen -t ed25519 -N "" -f "$DEPLOY_KEY_STORE" -C "wildchat pod deploy key (read-only)" > /dev/null
fi
mkdir -p /root/.ssh && chmod 700 /root/.ssh
cp "$DEPLOY_KEY_STORE" "$DEPLOY_KEY" && chmod 600 "$DEPLOY_KEY"
cp "$DEPLOY_KEY_STORE.pub" "$DEPLOY_KEY.pub"
export GIT_SSH_COMMAND="ssh -i $DEPLOY_KEY -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
if ! git ls-remote "$REPO_SSH" > /dev/null 2>&1; then
  echo
  echo "GitHub does not accept this Pod's deploy key yet. Add it as a READ-ONLY deploy key:"
  echo "  https://github.com/JessSanChen/wildchat-labeling/settings/keys  ->  Add deploy key"
  echo "  (leave 'Allow write access' unticked). Paste this public key:"
  echo
  cat "$DEPLOY_KEY_STORE.pub"
  echo
  echo "Then re-run: bash /workspace/pod-setup.sh $COMMIT"
  exit 3
fi

echo "== 5/6 clone at pinned commit $COMMIT"
cd "$CODE_ROOT"
if [[ ! -d wildchat-labeling/.git ]]; then
  git clone --quiet "$REPO_SSH" wildchat-labeling
fi
cd wildchat-labeling
git fetch --quiet origin
git checkout --quiet --detach "$COMMIT"
echo "HEAD is now: $(git rev-parse HEAD)"

echo "== 6/6 python environment"
uv sync --frozen
uv run wildchat-labeling --help > /dev/null && echo "cli ok"

cat <<MSG

Done. Next steps (you, on the Pod, from $CODE_ROOT/wildchat-labeling):
  tmux new -s setup                       # start a session that survives disconnects
  uv run hf auth login                           # paste your HF token when prompted; it stays on the Pod
  uv run hf download yuntian-deng/WildChat-4.8M-Full --repo-type dataset \\
     --revision 462d2dc4d4189436bc0d54313b4fd925f1fe93eb \\
     --local-dir $DATA_ROOT/$REV/source
  Ctrl-b then d to detach; 'tmux attach -t setup' to come back.
MSG
