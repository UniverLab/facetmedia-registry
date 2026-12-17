/* Review marks: read and write the preview server's review endpoint with the
   session token the served document carries.

   The server injects the token into the record it serves (`review_token`);
   every request below sends it back as `X-Facet-Token`, the same header the
   gallery viewer uses for its tools. A 404 or 403 means the server has no
   review endpoint (an older facet): the viewer hides the mark controls and
   keeps playing. Anything else that fails keeps the person's text on screen
   with the reason, and never claims a mark the server did not confirm. */

let sessionToken = "";

/** The session token in the served record, remembered for the calls below. */
export function getToken(record) {
  const token = typeof record?.review_token === "string" ? record.review_token : "";
  sessionToken = token;
  return token;
}

function headers() {
  return { "X-Facet-Token": sessionToken };
}

function unavailable(status) {
  return status === 404 || status === 403;
}

/** The server's reason when the save failed, or the bare HTTP status. */
async function reason(response) {
  try {
    const data = await response.json();
    if (data && typeof data.error === "string" && data.error.trim() !== "") {
      return data.error;
    }
  } catch {
    /* the body is not JSON: fall through to the plain text below */
  }
  try {
    const text = (await response.text()).trim();
    if (text !== "") return text.slice(0, 200);
  } catch {
    /* an empty body still names its status below */
  }
  return `HTTP ${response.status}`;
}

function cleanMark(mark) {
  if (!mark || typeof mark !== "object") return null;
  const at = Number(mark.t_s ?? mark.t);
  if (!Number.isFinite(at) || at < 0) return null;
  if (typeof mark.text !== "string" || mark.text.trim() === "") return null;
  return { t_s: at, text: mark.text };
}

/** Every mark the server holds, oldest first. */
export async function loadMarks() {
  let response;
  try {
    response = await fetch("/review.json", { headers: headers() });
  } catch (error) {
    return { ok: false, status: 0, error: error?.message ?? String(error) };
  }
  if (unavailable(response.status)) return { ok: false, status: response.status, unavailable: true };
  if (!response.ok) return { ok: false, status: response.status, error: await reason(response) };
  let data;
  try {
    data = await response.json();
  } catch {
    return { ok: false, status: response.status, error: "the server answered no JSON" };
  }
  const marks = Array.isArray(data?.marks) ? data.marks.map(cleanMark).filter(Boolean) : [];
  return { ok: true, status: response.status, marks };
}

function cleanImageMark(mark) {
  if (!mark || typeof mark !== "object") return null;
  const coords = [mark.x, mark.y, mark.w, mark.h];
  if (coords.some((value) => !Number.isInteger(value) || value < 0)) return null;
  if (typeof mark.text !== "string" || mark.text.trim() === "") return null;
  return { x: mark.x, y: mark.y, w: mark.w, h: mark.h, text: mark.text };
}

/** Every image mark the server holds, oldest first. */
export async function loadImageMarks() {
  let response;
  try {
    response = await fetch("/review.json", { headers: headers() });
  } catch (error) {
    return { ok: false, status: 0, error: error?.message ?? String(error) };
  }
  if (unavailable(response.status)) return { ok: false, status: response.status, unavailable: true };
  if (!response.ok) return { ok: false, status: response.status, error: await reason(response) };
  let data;
  try {
    data = await response.json();
  } catch {
    return { ok: false, status: response.status, error: "the server answered no JSON" };
  }
  const marks = Array.isArray(data?.marks)
    ? data.marks.map(cleanImageMark).filter(Boolean)
    : [];
  return { ok: true, status: response.status, marks };
}

/** Save one image mark the server confirms; only that confirmation counts. */
export async function saveImageMark(x, y, w, h, text) {
  let response;
  try {
    response = await fetch("/review/add", {
      method: "POST",
      headers: { ...headers(), "Content-Type": "application/json" },
      body: JSON.stringify({ x, y, w, h, text }),
    });
  } catch (error) {
    return { ok: false, status: 0, error: error?.message ?? String(error) };
  }
  if (unavailable(response.status)) return { ok: false, status: response.status, unavailable: true };
  if (!response.ok) return { ok: false, status: response.status, error: await reason(response) };
  let data;
  try {
    data = await response.json();
  } catch {
    return { ok: false, status: response.status, error: "the server answered no JSON" };
  }
  const mark = cleanImageMark(data?.mark);
  if (!mark) return { ok: false, status: response.status, error: "the server answered no mark" };
  return { ok: true, status: response.status, mark };
}

/** Save one mark the server confirms; only that confirmation counts. */
export async function saveMark(t_s, text) {
  let response;
  try {
    response = await fetch("/review/add", {
      method: "POST",
      headers: { ...headers(), "Content-Type": "application/json" },
      body: JSON.stringify({ t_s, text }),
    });
  } catch (error) {
    return { ok: false, status: 0, error: error?.message ?? String(error) };
  }
  if (unavailable(response.status)) return { ok: false, status: response.status, unavailable: true };
  if (!response.ok) return { ok: false, status: response.status, error: await reason(response) };
  let data;
  try {
    data = await response.json();
  } catch {
    return { ok: false, status: response.status, error: "the server answered no JSON" };
  }
  const mark = cleanMark(data?.mark);
  if (!mark) return { ok: false, status: response.status, error: "the server answered no mark" };
  return { ok: true, status: response.status, mark };
}
