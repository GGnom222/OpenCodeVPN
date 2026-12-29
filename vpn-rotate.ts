import { Plugin } from "@opencode/plugin"
import { spawn } from "node:child_process"
import { appendFileSync, existsSync, mkdirSync, readFileSync } from "node:fs"
import { homedir } from "node:os"
import { join } from "node:path"

// Rotates the OpenCode Router/Xray node when the opencode free tier answers 429
// (provider.free-limit), then lets OpenCode retry the same request on the new IP.
// If the retries are exhausted, the failed session is continued automatically.

const SCRIPT = process.env.OPENCODE_VPN_ROTATE_SCRIPT ?? join(homedir(), "OpenCodeVPN", "vpn-rotate.ps1")
const POWERSHELL = join(process.env.SystemRoot ?? "C:\\Windows", "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
const LOG_DIR = join(process.env.LOCALAPPDATA ?? join(homedir(), "AppData", "Local"), "OpenCodeVPN")
const LOG_FILE = join(LOG_DIR, "rotate.log")
const SETTINGS_FILE = join(LOG_DIR, "settings.json")
const ROTATE_TIMEOUT_MS = 180_000
const MAX_RETRY_ATTEMPTS = 60
const DEDUPE_MS = 1_000
const RETRY_DELAY_MS = 1_200
const AUTO_CONTINUE_MAX = 3
const AUTO_CONTINUE_WINDOW_MS = 10 * 60_000
const AUTO_CONTINUE_TEXT =
  "Предыдущий запрос прервался из-за временного лимита бесплатной модели. VPN-узел уже сменён, IP изменён. Продолжи задачу с того места, где остановился, не повторяя уже сделанное."
const DAILY_LIMIT_RE = /daily free limit|free_daily_limit_exceeded/i

type RotateResult = {
  ok: boolean
  rotated?: boolean
  fromId?: number
  toId?: number
  fromIp?: string | null
  toIp?: string
  attempts?: number
  ms?: number
  shared?: boolean
  error?: string
}

type ErrorLike = { type?: string; message?: string; status?: number }

let inflight: Promise<RotateResult> | null = null
let lastResult: RotateResult | null = null
let lastResultAt = 0
const continueState = new Map<string, { count: number; resetAt: number }>()
const sessionEpoch = new Map<string, number>()

function log(message: string) {
  try {
    if (!existsSync(LOG_DIR)) mkdirSync(LOG_DIR, { recursive: true })
    appendFileSync(LOG_FILE, `[${new Date().toISOString()}] [plugin] ${message}\n`, "utf8")
  } catch {
    // logging must never break the hook
  }
}

function runRotation(reason: string): Promise<RotateResult> {
  return new Promise((resolve) => {
    const child = spawn(
      POWERSHELL,
      ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", SCRIPT, "-Reason", reason],
      { windowsHide: true, stdio: ["ignore", "pipe", "pipe"] },
    )
    let stdout = ""
    let stderr = ""
    let settled = false
    const finish = (result: RotateResult) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      resolve(result)
    }
    const timer = setTimeout(() => {
      try {
        child.kill()
      } catch {}
      finish({ ok: false, error: `rotation timed out after ${ROTATE_TIMEOUT_MS} ms` })
    }, ROTATE_TIMEOUT_MS)

    child.stdout.setEncoding("utf8")
    child.stderr.setEncoding("utf8")
    child.stdout.on("data", (chunk: string) => (stdout += chunk))
    child.stderr.on("data", (chunk: string) => (stderr += chunk))
    child.on("error", (error) => finish({ ok: false, error: `spawn failed: ${error.message}` }))
    child.on("close", () => {
      const text = stdout.trim()
      if (!text) {
        finish({ ok: false, error: stderr.trim() || "vpn-rotate.ps1 produced no output" })
        return
      }
      try {
        const parsed = JSON.parse(text.split(/\r?\n/).filter(Boolean).pop() ?? text) as RotateResult
        finish(parsed)
      } catch (error) {
        finish({ ok: false, error: `bad rotation output: ${String(error)} :: ${text.slice(0, 300)}` })
      }
    })
  })
}

function rotate(reason: string): Promise<RotateResult> {
  if (inflight) return inflight
  const now = Date.now()
  if (lastResult?.ok && now - lastResultAt < DEDUPE_MS) {
    return Promise.resolve({ ...lastResult, shared: true })
  }
  log(`rotate requested: ${reason}`)
  inflight = runRotation(reason)
    .then((result) => {
      lastResult = result
      lastResultAt = Date.now()
      if (result.ok) {
        log(`rotated ${result.fromId} -> ${result.toId} | IP ${result.fromIp ?? "?"} -> ${result.toIp ?? "?"} | ${result.ms ?? "?"} ms`)
      } else {
        log(`rotation failed: ${result.error ?? "unknown error"}`)
      }
      return result
    })
    .finally(() => {
      inflight = null
    })
  return inflight
}

function autoRotateEnabled(): boolean {
  try {
    const parsed = JSON.parse(readFileSync(SETTINGS_FILE, "utf8")) as { auto_rotate?: boolean }
    return parsed.auto_rotate !== false
  } catch {
    return true
  }
}

// The daily per-model limit is not IP-based, so rotating cannot help there.
function isDailyLimit(error: ErrorLike): boolean {
  return error.type === "provider.quota" || DAILY_LIMIT_RE.test(error.message ?? "")
}

function isFreeLimit(error: ErrorLike): boolean {
  if (isDailyLimit(error)) return false
  if (error.type === "provider.free-limit") return true
  const message = error.message ?? ""
  if (/FreeUsageLimitError|free usage limit reached|free models work in opencode/i.test(message)) return true
  return error.status === 429
}

export default Plugin.define({
  id: "vpn-rotate",
  async setup(ctx) {
    await ctx.session.hook(
      "http.response",
      async (event) => {
        if (event.response.status !== 429) return
        let body = ""
        try {
          body = await event.response.clone().text()
        } catch {}
        if (DAILY_LIMIT_RE.test(body)) {
          log(`http 429 (${event.kind}) ignored: daily free limit is not IP-based`)
          return
        }
        if (!autoRotateEnabled()) {
          log("http 429 ignored: auto_rotate disabled in OpenCode VPN settings")
          return
        }
        log(`http 429 (${event.kind})`)
        void rotate(`http-429-${event.kind}`)
      },
      { providerID: "opencode" },
    )

    await ctx.session.hook(
      "retry",
      async (event) => {
        if (isDailyLimit(event.error)) {
          log(`retry hook: daily free limit (${event.error.type}); not rotating`)
          return
        }
        if (!isFreeLimit(event.error)) return
        if (!autoRotateEnabled()) {
          log("retry hook: auto_rotate disabled in OpenCode VPN settings; leaving default decision")
          return
        }
        if (event.attempt > MAX_RETRY_ATTEMPTS) {
          log(`retry limit reached (attempt ${event.attempt}); giving up`)
          event.decision = { retry: false }
          return
        }
        log(`retry hook: attempt=${event.attempt} type=${event.error.type} status=${event.error.status ?? "?"}`)
        const result = await rotate(`retry-${event.error.type ?? event.error.status ?? "429"}`)
        if (result.ok) {
          event.decision = { retry: true, delay: RETRY_DELAY_MS }
        } else {
          event.decision = { retry: false }
        }
      },
      { providerID: "opencode" },
    )

    // Fallback for when the built-in retry budget is exhausted: rotate once more
    // and wake the failed session with a synthetic "continue" message.
    const continueSession = async (sessionID: string, error: ErrorLike, epoch: number) => {
      const session = await ctx.session.get({ sessionID }).catch(() => undefined)
      if (!session || session.parentID) return
      const now = Date.now()
      let state = continueState.get(sessionID)
      if (!state || now > state.resetAt) {
        state = { count: 0, resetAt: now + AUTO_CONTINUE_WINDOW_MS }
        continueState.set(sessionID, state)
      }
      if (state.count >= AUTO_CONTINUE_MAX) {
        log(`auto-continue limit reached for ${sessionID}; leaving the session failed`)
        return
      }
      state.count++
      log(`auto-continue ${state.count}/${AUTO_CONTINUE_MAX} for ${sessionID} after ${error.type}`)
      const result = await rotate(`auto-continue-${error.type ?? "free-limit"}`)
      if (!result.ok) {
        log(`auto-continue: rotation failed: ${result.error ?? "unknown error"}`)
        return
      }
      // The user may have retried manually (or the session finished) while the node was rotating.
      if ((sessionEpoch.get(sessionID) ?? 0) !== epoch) {
        log(`auto-continue: ${sessionID} changed state during rotation; skipping synthetic prompt`)
        return
      }
      try {
        await ctx.session.synthetic({
          sessionID,
          text: AUTO_CONTINUE_TEXT,
          metadata: { source: "vpn-rotate" },
        })
        log(`auto-continue: synthetic prompt sent to ${sessionID}`)
      } catch (error) {
        log(`auto-continue: synthetic prompt failed: ${String(error)}`)
      }
    }

    const controller = new AbortController()
    void (async () => {
      try {
        for await (const event of ctx.event.subscribe({
          types: [
            "session.execution.started",
            "session.execution.succeeded",
            "session.execution.failed",
            "session.execution.interrupted",
          ],
          signal: controller.signal,
        })) {
          const sessionID = event.data.sessionID
          if (event.type === "session.execution.succeeded" || event.type === "session.execution.interrupted") {
            sessionEpoch.delete(sessionID)
            continueState.delete(sessionID)
            continue
          }
          const epoch = (sessionEpoch.get(sessionID) ?? 0) + 1
          sessionEpoch.set(sessionID, epoch)
          if (event.type !== "session.execution.failed") continue
          const error = event.data.error
          if (!isFreeLimit(error) || !autoRotateEnabled()) continue
          void continueSession(sessionID, error, epoch)
        }
      } catch (error) {
        if (!controller.signal.aborted) log(`event subscription stopped: ${String(error)}`)
      }
    })()

    return () => controller.abort()
  },
})
