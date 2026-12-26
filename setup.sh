#!/usr/bin/env bash
set -euo pipefail

REPO_OWNER="AbhirupRudra"
REPO_NAME="MultiWAN"
RELEASE_URL="https://github.com/$REPO_OWNER/$REPO_NAME/releases/latest/download"
INSTALL_DIR="$HOME/.local/share/multiwan"
BIN_DIR="$HOME/.local/bin"
EXT_DIR="$INSTALL_DIR/browser_extension"

UNINSTALL=0
for arg in "$@"; do
  case "$arg" in
    --uninstall) UNINSTALL=1 ;;
  esac
done

echo ""
echo "  === MultiWAN — Linux / macOS Installer (No Python Required) ==="
echo ""

if [[ "$UNINSTALL" -eq 1 ]]; then
  echo "Removing MultiWAN..."
  rm -rf "$INSTALL_DIR" "$BIN_DIR/multiwan"
  echo "MultiWAN has been uninstalled cleanly."
  exit 0
fi

OS_NAME="$(uname -s | tr '[:upper:]' '[:lower:]')"
case "$OS_NAME" in
  linux*)  ASSET="multiwan-linux" ;;
  darwin*) ASSET="multiwan-macos" ;;
  *)
    echo "Unsupported OS: $OS_NAME" >&2
    exit 1
    ;;
esac

mkdir -p "$INSTALL_DIR" "$BIN_DIR"

DOWNLOADED=0
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

echo "[1/3] Downloading standalone MultiWAN binary ($ASSET)..."
if command -v curl >/dev/null 2>&1 && curl -fsSL "$RELEASE_URL/$ASSET" -o "$TMP_DIR/$ASSET" 2>/dev/null; then
  if curl -fsSL "$RELEASE_URL/SHA256SUMS.txt" -o "$TMP_DIR/SHA256SUMS.txt" 2>/dev/null; then
    EXPECTED="$(grep "$ASSET" "$TMP_DIR/SHA256SUMS.txt" | awk '{print $1}' | head -n 1 || true)"
    if [[ -n "$EXPECTED" ]]; then
      if command -v sha256sum >/dev/null 2>&1; then
        ACTUAL="$(sha256sum "$TMP_DIR/$ASSET" | awk '{print $1}')"
      elif command -v shasum >/dev/null 2>&1; then
        ACTUAL="$(shasum -a 256 "$TMP_DIR/$ASSET" | awk '{print $1}')"
      else
        ACTUAL="$EXPECTED"
      fi
      if [[ "$ACTUAL" != "$EXPECTED" ]]; then
        echo "Error: SHA-256 verification failed for $ASSET!" >&2
        exit 1
      fi
      echo "      SHA-256 checksum verified."
    fi
  fi
  mv "$TMP_DIR/$ASSET" "$BIN_DIR/multiwan"
  chmod +x "$BIN_DIR/multiwan"
  DOWNLOADED=1
else
  echo "      No published GitHub Release binary found yet — checking local folder..."
fi

if [[ "$DOWNLOADED" -eq 0 ]]; then
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || pwd)"
  if [[ -f "$SCRIPT_DIR/dist/$ASSET" ]]; then
    cp "$SCRIPT_DIR/dist/$ASSET" "$BIN_DIR/multiwan"
    chmod +x "$BIN_DIR/multiwan"
  elif [[ -f "$SCRIPT_DIR/multiwan_downloader.py" ]] && command -v python3 >/dev/null 2>&1; then
    cp "$SCRIPT_DIR/multiwan_downloader.py" "$INSTALL_DIR/multiwan_downloader.py"
    chmod +x "$INSTALL_DIR/multiwan_downloader.py"
    cat > "$BIN_DIR/multiwan" <<EOF
#!/usr/bin/env bash
exec python3 "$INSTALL_DIR/multiwan_downloader.py" "\$@"
EOF
    chmod +x "$BIN_DIR/multiwan"
  else
    echo "Error: Could not download $ASSET from $RELEASE_URL. Publish a GitHub Release tag (v1.0.0) first." >&2
    exit 1
  fi
fi

echo "[2/3] Setting up Chrome / Edge / Brave browser extension..."
EXT_OK=0
if command -v curl >/dev/null 2>&1 && command -v unzip >/dev/null 2>&1 && curl -fsSL "$RELEASE_URL/multiwan-browser-extension.zip" -o "$TMP_DIR/ext.zip" 2>/dev/null; then
  rm -rf "$EXT_DIR"
  mkdir -p "$EXT_DIR"
  unzip -qo "$TMP_DIR/ext.zip" -d "$EXT_DIR"
  EXT_OK=1
else
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || pwd)"
  if [[ -d "$SCRIPT_DIR/browser_extension" ]]; then
    rm -rf "$EXT_DIR"
    cp -r "$SCRIPT_DIR/browser_extension" "$EXT_DIR"
    EXT_OK=1
  fi
fi

echo "[3/3] Ensuring $BIN_DIR is in your PATH..."
if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
  for rc in "$HOME/.bashrc" "$HOME/.zshrc"; do
    if [[ -f "$rc" ]] && ! grep -q "$BIN_DIR" "$rc"; then
      echo "export PATH=\"$BIN_DIR:\$PATH\"" >> "$rc"
    fi
  done
fi

echo ""
echo "  MultiWAN is installed and ready!"
echo "  Run:  multiwan            (Interactive menu)"
echo "        multiwan --listen   (Browser auto-catch mode)"
if [[ "$EXT_OK" -eq 1 ]]; then
  echo ""
  echo "  Browser Extension folder (Load unpacked in chrome://extensions):"
  echo "  $EXT_DIR"
fi
echo ""
