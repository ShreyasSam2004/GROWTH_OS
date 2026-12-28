import { NextResponse, type NextRequest } from "next/server";

/**
 * The browser only ever talks to this origin, so session cookies stay first-party.
 * The API address is read at run time, which lets one built image run anywhere.
 */
export function proxy(request: NextRequest) {
  const api = process.env.INTERNAL_API_URL ?? "http://127.0.0.1:8100";
  const { pathname, search } = request.nextUrl;
  if (pathname.startsWith("/u/")) {
    // Mail providers send a one-click unsubscribe as a POST to the same address people open.
    if (request.method !== "POST") return NextResponse.next();
    return NextResponse.rewrite(new URL(`/api/public/unsubscribe/${pathname.slice(3)}`, api));
  }
  return NextResponse.rewrite(new URL(`${pathname}${search}`, api));
}

export const config = { matcher: ["/api/:path*", "/u/:path*"] };
