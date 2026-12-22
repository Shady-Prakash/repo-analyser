export class ApiError extends Error {
  constructor(message, status, data = {}) {
    super(message);
    this.status = status;   // 0 means the server could not be reached
    this.data = data;
  }
}

/** JSON fetch with readable errors. `sameSite` adds the header cookie-authenticated writes need. */
export async function api(path, { method = "GET", body, signal, sameSite = false } = {}) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (sameSite) headers["X-Requested-With"] = "repo-analyser";
  let response;
  try {
    response = await fetch(path, {
      method, headers, signal, credentials: "same-origin",
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (err) {
    if (err.name === "AbortError") throw err;
    throw new ApiError("Couldn't reach the server.", 0);
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail;
    const message = typeof detail === "string" ? detail : detail?.message || "";
    throw new ApiError(message, response.status, data);
  }
  return data;
}
