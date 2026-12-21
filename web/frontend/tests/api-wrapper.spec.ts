import { test, expect } from "@playwright/test"
import { apiGet, apiPost, ApiError } from "../lib/api"

const original = globalThis.fetch
test.afterEach(() => { globalThis.fetch = original })

test("并发 GET 只合并同一账号的请求", async () => {
  let calls = 0
  globalThis.fetch = async url => {
    calls++
    return Response.json({ account: new URL(String(url)).searchParams.get("account") })
  }
  const results = await Promise.all(["a", "a", "ab"].map(account => apiGet("/test", { account })))
  expect(results.map(r => r.account)).toEqual(["a", "a", "ab"])
  expect(calls).toBe(2)
})

test("GET 服务错误后重试，POST 发送请求体", async () => {
  let calls = 0
  globalThis.fetch = async (_, init) => {
    if (++calls === 1) return Response.json({}, { status: 500 })
    return Response.json({ success: true, body: init?.body, method: init?.method })
  }
  expect(await apiGet("/test", {}, { retries: 2 })).toMatchObject({ success: true })
  expect(await apiPost("/test", { data: "test" })).toMatchObject({
    method: "POST", body: JSON.stringify({ data: "test" }),
  })
  expect(calls).toBe(3)
})

test("超时与 API 错误保留状态和详情", async () => {
  globalThis.fetch = (_, init) => new Promise((_, reject) => {
    init?.signal?.addEventListener("abort", () => reject(new DOMException("timeout", "AbortError")))
  })
  await expect(apiGet("/test", {}, { timeout: 10, retries: 1 })).rejects.toMatchObject({ status: 408 })
  expect(new ApiError(404, { error: "missing" }, "Not found")).toMatchObject({
    status: 404, detail: { error: "missing" }, message: "Not found",
  })
})
