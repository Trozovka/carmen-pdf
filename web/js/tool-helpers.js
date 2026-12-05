// eslint-disable-next-line no-unused-vars
export function emptyStateHtml(_message) {
  return `
    <div class="drop-zone-empty-state">
      <p class="drop-zone-what">Join, split, tidy and edit PDF files on your own computer.
        Nothing is uploaded.</p>
      <div class="drop-zone-icon">&#128196;</div>
      <p class="drop-zone-title">Drag and drop a PDF here</p>
      <p class="drop-zone-fallback">or <a href="#" onclick="window.openFileViaBrowse(); return false;">click to browse</a></p>
      <ol class="start-steps">
        <li>1. Open a PDF.</li>
        <li>2. Pick a tool in the row above.</li>
        <li>3. The new file is saved in Documents, folder "Simple PDF Editor Output".</li>
      </ol>
    </div>
  `;
}

export function setStatus(el, message, isError = false) {
  if (!el) return;
  el.textContent = message;
  el.classList.toggle('error', isError);
}

export async function isDocumentLoaded() {
  const info = await window.pywebview.api.get_document_info();
  return info.loaded;
}

export async function fileToBase64(file) {
  const buffer = await file.arrayBuffer();
  let binary = '';
  const bytes = new Uint8Array(buffer);
  for (let i = 0; i < bytes.byteLength; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary);
}
