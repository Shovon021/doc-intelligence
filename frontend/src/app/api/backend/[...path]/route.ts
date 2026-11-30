import { NextRequest, NextResponse } from "next/server";

const BACKEND_URL = process.env.BACKEND_URL || "http://127.0.0.1:8000";
const SERVER_API_KEY = process.env.API_KEY || "";

async function proxyRequest(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> },
) {
  const { path } = await context.params;
  const targetPath = path.map((seg) => encodeURIComponent(seg)).join("/");
  const search = req.nextUrl.search || "";
  const targetUrl = `${BACKEND_URL.replace(/\/+$/, "")}/${targetPath}${search}`;

  const forwardHeaders = new Headers();
  const contentType = req.headers.get("content-type");
  if (contentType) {
    forwardHeaders.set("content-type", contentType);
  }

  // Inject server-side API key so no secret ever lives in client JS or NEXT_PUBLIC_* vars.
  // Allow an explicit session override header only if server key is unset or explicitly passed.
  const userSuppliedKey = req.headers.get("x-api-key");
  const effectiveKey = userSuppliedKey || SERVER_API_KEY;
  if (effectiveKey) {
    forwardHeaders.set("X-API-Key", effectiveKey);
  }

  // Forward optional user BYOK LLM settings for in-memory extraction
  for (const h of ["x-llm-provider", "x-llm-api-key", "x-llm-model"]) {
    const val = req.headers.get(h);
    if (val) forwardHeaders.set(h, val);
  }

  const method = req.method.toUpperCase();
  const body = method === "GET" || method === "HEAD" ? undefined : await req.arrayBuffer();

  try {
    const upstream = await fetch(targetUrl, {
      method,
      headers: forwardHeaders,
      body,
    });

    const respHeaders = new Headers();
    const upType = upstream.headers.get("content-type");
    if (upType) respHeaders.set("content-type", upType);
    const upDisp = upstream.headers.get("content-disposition");
    if (upDisp) respHeaders.set("content-disposition", upDisp);

    return new NextResponse(upstream.body, {
      status: upstream.status,
      headers: respHeaders,
    });
  } catch (err) {
    const msg = err instanceof Error ? err.message : "Backend proxy error";
    return NextResponse.json({ detail: `Proxy error: ${msg}` }, { status: 502 });
  }
}

export const GET = proxyRequest;
export const POST = proxyRequest;
export const PATCH = proxyRequest;
export const DELETE = proxyRequest;
export const PUT = proxyRequest;
