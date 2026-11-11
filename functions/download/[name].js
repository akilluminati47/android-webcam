// /download/<name>: the two downloads, from the R2 bucket bound as FILES. Nothing else in the
// bucket is reachable. GET and HEAD, resumable (Range), with conditional requests (ETag).
const FILES = {
  "uAndroid-Webcam-Setup.exe": "application/vnd.microsoft.portable-executable",
  "android-webcam.apk": "application/vnd.android.package-archive",
};

function plain(status, text, extra = {}) {
  return new Response(text, {
    status,
    headers: { "content-type": "text/plain; charset=utf-8", "x-content-type-options": "nosniff", ...extra },
  });
}

function contentRange(range, size) {        // R2 leaves the unused fields undefined
  const start = range.suffix !== undefined ? Math.max(0, size - range.suffix) : range.offset ?? 0;
  const end = range.suffix === undefined && range.length !== undefined ? start + range.length - 1 : size - 1;
  return `bytes ${start}-${end}/${size}`;
}

export async function onRequest({ request, env, params }) {
  const name = params.name;
  const type = Object.hasOwn(FILES, name) ? FILES[name] : null;
  if (!type) return plain(404, "Not found\n");
  if (request.method !== "GET" && request.method !== "HEAD") return plain(405, "GET or HEAD\n", { allow: "GET, HEAD" });

  let obj;
  try {
    obj = request.method === "HEAD"
      ? await env.FILES.head(name)
      : await env.FILES.get(name, { range: request.headers, onlyIf: request.headers });
  } catch {
    return plain(416, "Bad range\n");          // R2 refuses a range it cannot serve
  }
  if (!obj) return plain(404, "Not found\n");

  const headers = new Headers({
    "content-type": type,
    "content-disposition": `attachment; filename="${name}"`,
    "etag": obj.httpEtag,
    "last-modified": obj.uploaded.toUTCString(),
    "accept-ranges": "bytes",
    "cache-control": "public, max-age=3600",
    "x-content-type-options": "nosniff",
    "x-robots-tag": "noindex",
  });

  if (request.method === "HEAD") {
    headers.set("content-length", String(obj.size));
    return new Response(null, { headers });
  }
  if (!("body" in obj)) return new Response(null, { status: 304, headers });     // If-None-Match matched
  if (obj.range && request.headers.has("range")) {
    headers.set("content-range", contentRange(obj.range, obj.size));
    return new Response(obj.body, { status: 206, headers });
  }
  return new Response(obj.body, { headers });
}
