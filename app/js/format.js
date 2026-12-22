/**
 * Utilitarios de formatacao segura para texto rico das questoes FGV.
 * Preserva <u>...</u> e converte **negrito**, *italico* e quebras de linha.
 */

export function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function renderRichText(raw) {
  if (!raw) return "";
  // Protege tags <u> e </u> antes do escape HTML
  const tokenized = String(raw)
    .replace(/<u>/gi, "\u0000U_OPEN\u0000")
    .replace(/<\/u>/gi, "\u0000U_CLOSE\u0000");

  let html = escapeHtml(tokenized);

  // Restaura <u> e </u> apenas se balanceadas
  const opens = (html.match(/\u0000U_OPEN\u0000/g) || []).length;
  const closes = (html.match(/\u0000U_CLOSE\u0000/g) || []).length;
  if (opens > 0 && opens === closes) {
    html = html
      .replace(/\u0000U_OPEN\u0000/g, "<u>")
      .replace(/\u0000U_CLOSE\u0000/g, "</u>");
  } else {
    html = html.replace(/\u0000U_(?:OPEN|CLOSE)\u0000/g, "");
  }

  // Negrito (**texto**) e italico (*texto*)
  html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  html = html.replace(/(?<!\*)\*([^*\n]+)\*(?!\*)/g, "<em>$1</em>");

  // Quebras de linha
  html = html.replace(/\n/g, "<br>");
  return html;
}

export function stripHtmlAndMd(raw) {
  return String(raw ?? "")
    .replace(/<\/?u>/gi, "")
    .replace(/\*\*|\*/g, "")
    .trim();
}
