export function downloadFile(name, content, type) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** GitHub pre-fills a new issue from the URL; keep it under its ~8 KB URL limit. */
export function reviewIssueUrl(repo, review) {
  const title = "Repository review: suggested improvements";
  const build = (text) => `https://github.com/${repo}/issues/new?title=${encodeURIComponent(title)}&body=${encodeURIComponent(text)}`;
  let body = review;
  while (build(body).length > 7500 && body.length > 200) body = body.slice(0, Math.floor(body.length * 0.85));
  if (body !== review) body += "\n\n_(Review shortened to fit. Full version in Repo Analyser.)_";
  return build(body);
}

export function fileLink(proposal, item) {
  const path = item.file.split("/").map(encodeURIComponent).join("/");
  return `https://github.com/${proposal.repository}/blob/${proposal.base_sha}/${path}${item.line ? `#L${item.line}` : ""}`;
}
