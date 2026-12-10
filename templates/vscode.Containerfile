# The VS Code tab's image: openvscode-server with dev tools. Built on first use; a change here or in [vscode] packages builds it again.
FROM docker.io/gitpod/openvscode-server:latest
ARG PACKAGES=""
USER root
RUN curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /usr/share/keyrings/githubcli-archive-keyring.gpg \
 && echo "deb [signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list \
 && apt-get update && apt-get install -y --no-install-recommends gh make openssh-client $PACKAGES \
 && rm -rf /var/lib/apt/lists/*
# The browser's product config is baked into workbench.js (product.json is not read there). Without defaultChatAgent the
# chat setup never runs, so chat.disableAIFeatures cannot hide the chat panel
RUN sed -i 's/,quality:"stable",version:"/,defaultChatAgent:{extensionId:"GitHub.copilot",chatExtensionId:"GitHub.copilot-chat"}&/' \
    /home/.openvscode-server/out/vs/code/browser/workbench/workbench.js
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/
# The host's git config is mounted read-only under /etc/dashboard-git (git skips a missing include); gh answers for github.com when GH_TOKEN is set
RUN printf '%s\n' '[include]' '	path = /etc/dashboard-git/xdg/config' '	path = /etc/dashboard-git/gitconfig' \
    '[safe]' '	directory = *' '[credential "https://github.com"]' '	helper = !gh auth git-credential' > /etc/gitconfig
USER openvscode-server
