import { useEffect, useState } from "react";
import { ArrowLeft, ExternalLink, KeyRound, RefreshCw } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { useWorkerAuth, WORKER_OTP_RESEND_COOLDOWN_SECONDS } from "./WorkerAuthContext";
import { getWorkerApiErrorMessage } from "./workerApi";
import { formatWorkerDate } from "./workerStatus";

const PRIMARY_BUTTON_CLASS =
  "inline-flex min-h-12 w-full items-center justify-center gap-2 rounded-xl bg-wa-teal px-5 text-base font-semibold text-white transition hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30 disabled:cursor-not-allowed disabled:opacity-55";

export default function WorkerVerifyOtpPage() {
  const navigate = useNavigate();
  const {
    pendingPhone,
    whatsappLink,
    otpRequestedAt,
    loginNotice,
    clearLoginNotice,
    requestOtp,
    verifyOtp,
    refreshWorker,
    hasSession,
    worker,
  } = useWorkerAuth();
  const [otp, setOtp] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [resending, setResending] = useState(false);
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    const intervalId = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(intervalId);
  }, []);

  useEffect(() => {
    if (worker) navigate("/worker/assignments", { replace: true });
  }, [navigate, worker]);

  const secondsUntilResend = Math.max(
    0,
    Math.ceil(
      (otpRequestedAt +
        WORKER_OTP_RESEND_COOLDOWN_SECONDS * 1000 -
        now) /
        1000
    )
  );

  async function handleVerify(event) {
    event.preventDefault();
    setError("");
    clearLoginNotice();
    if (!/^\d{6}$/.test(otp)) {
      setError("Enter the six-digit OTP.");
      return;
    }

    setSubmitting(true);
    try {
      await verifyOtp(otp);
      navigate("/worker/assignments", { replace: true });
    } catch (verifyError) {
      if (verifyError.status === 401) {
        setError("That OTP is invalid or expired. Request a new code and try again.");
      } else if (hasSession) {
        setError(
          "Your code was accepted, but your profile could not be loaded."
        );
      } else {
        setError(
          getWorkerApiErrorMessage(
            verifyError,
            "Unable to verify the OTP. Try again."
          )
        );
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function handleResend() {
    if (secondsUntilResend > 0 || resending) return;
    setError("");
    setResending(true);
    try {
      await requestOtp(pendingPhone);
      setOtp("");
    } catch (requestError) {
      setError(
        getWorkerApiErrorMessage(
          requestError,
          "Unable to request another OTP. Try again later."
        )
      );
    } finally {
      setResending(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-surface px-4 py-8">
      <section className="w-full max-w-md rounded-3xl border border-line bg-white p-6 shadow-[0_12px_40px_rgba(7,94,84,0.12)] dark:bg-[#111B21] sm:p-9">
        <Link
          to="/worker/login"
          className="mb-6 inline-flex min-h-11 items-center gap-2 rounded-lg pr-3 text-sm font-semibold text-muted hover:text-wa-teal-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          Change phone number
        </Link>

        <div className="mb-6 flex items-center gap-3">
          <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-wa-tint text-wa-teal-dark">
            <KeyRound className="h-6 w-6" aria-hidden="true" />
          </span>
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.16em] text-wa-teal">
              Verify your account
            </p>
            <h1 className="text-xl font-bold text-ink sm:text-2xl">
              Enter your OTP
            </h1>
          </div>
        </div>

        <p className="mb-5 text-sm leading-6 text-muted">
          Enter the six-digit code sent to{" "}
          <span className="font-semibold text-body">{pendingPhone}</span>.
        </p>

        {whatsappLink && (
          <div className="mb-5 rounded-xl border border-line bg-surface p-4">
            <p className="text-sm leading-6 text-body">
              First, continue to WhatsApp and manually send the prefilled{" "}
              <code className="rounded bg-wa-tint px-1 py-0.5 font-semibold text-wa-teal-dark">
                LOGIN &lt;request-code&gt;
              </code>{" "}
              message from your registered phone number. Return here after
              sending it to enter your OTP.
            </p>
            <a
              href={whatsappLink}
              target="_blank"
              rel="noopener noreferrer"
              className={`${PRIMARY_BUTTON_CLASS} mt-4 no-underline`}
            >
              Continue to WhatsApp
              <ExternalLink className="h-4 w-4" aria-hidden="true" />
            </a>
          </div>
        )}

        {loginNotice && (
          <p
            className="mb-4 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900"
            role="status"
          >
            {loginNotice}
          </p>
        )}
        {error && (
          <div
            className="mb-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800"
            role="alert"
          >
            <p>{error}</p>
            {hasSession && !worker && (
              <button
                type="button"
                className="mt-2 min-h-10 font-semibold underline"
                onClick={() =>
                  refreshWorker().catch(() => {
                    setError(
                      "Your profile is still unavailable. Check your connection and retry."
                    );
                  })
                }
              >
                Retry profile
              </button>
            )}
          </div>
        )}

        <form className="space-y-5" onSubmit={handleVerify}>
          <label className="block text-sm font-semibold text-body">
            Six-digit OTP
            <span className="relative mt-2 block">
              <KeyRound
                className="pointer-events-none absolute left-4 top-1/2 h-5 w-5 -translate-y-1/2 text-muted"
                aria-hidden="true"
              />
              <input
                aria-label="Six-digit OTP"
                className="min-h-14 w-full rounded-xl border border-line bg-white pl-12 pr-4 text-center text-2xl font-bold tracking-[0.45em] text-ink outline-none transition focus:border-wa-teal focus:ring-4 focus:ring-wa-green/20 dark:bg-[#182229]"
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                pattern="[0-9]{6}"
                maxLength={6}
                value={otp}
                onInput={(event) => {
                  setOtp(event.target.value.replace(/\D/g, "").slice(0, 6));
                  setError("");
                }}
              />
            </span>
          </label>

          <button
            type="submit"
            className={PRIMARY_BUTTON_CLASS}
            disabled={submitting || otp.length !== 6}
          >
            {submitting ? "Verifying..." : "Verify and continue"}
          </button>
        </form>

        <div className="mt-5 flex flex-col items-center gap-1 text-sm">
          <button
            type="button"
            className="inline-flex min-h-11 items-center gap-2 rounded-lg px-3 font-semibold text-wa-teal-dark hover:bg-wa-tint focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-50"
            disabled={secondsUntilResend > 0 || resending}
            onClick={handleResend}
          >
            <RefreshCw
              className={`h-4 w-4 ${resending ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            {resending
              ? "Requesting another code..."
              : secondsUntilResend > 0
                ? `Resend available in ${secondsUntilResend}s`
                : "Resend OTP"}
          </button>
          <p className="text-xs text-muted">
            For your security, codes expire and resend attempts are limited.
          </p>
        </div>

        <span className="sr-only">
          OTP requested {formatWorkerDate(otpRequestedAt)}
        </span>
      </section>
    </main>
  );
}
