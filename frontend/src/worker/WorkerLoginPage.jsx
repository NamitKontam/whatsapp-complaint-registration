import { useState } from "react";
import { ArrowRight, ClipboardList, Phone } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useWorkerAuth } from "./WorkerAuthContext";
import { getWorkerApiErrorMessage } from "./workerApi";
import { normalizeWorkerPhone } from "./workerStatus";

const INPUT_CLASS =
  "min-h-12 w-full rounded-xl border border-line bg-white px-4 text-base text-ink outline-none transition focus:border-wa-teal focus:ring-4 focus:ring-wa-green/20 dark:bg-[#182229]";
const PRIMARY_BUTTON_CLASS =
  "inline-flex min-h-12 w-full items-center justify-center gap-2 rounded-xl bg-wa-teal px-5 text-base font-semibold text-white transition hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30 disabled:cursor-not-allowed disabled:opacity-55";

export default function WorkerLoginPage() {
  const navigate = useNavigate();
  const { requestOtp, loginNotice, clearLoginNotice } = useWorkerAuth();
  const [phoneNumber, setPhoneNumber] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    clearLoginNotice();
    const normalizedPhone = normalizeWorkerPhone(phoneNumber);
    if (!normalizedPhone) {
      setError("Enter a valid international phone number.");
      return;
    }

    setSubmitting(true);
    try {
      await requestOtp(normalizedPhone);
      navigate("/worker/verify-otp");
    } catch (requestError) {
      setError(
        getWorkerApiErrorMessage(
          requestError,
          "Unable to submit the OTP request. Try again."
        )
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-surface px-4 py-8">
      <section className="w-full max-w-md rounded-3xl border border-line bg-white p-6 shadow-[0_12px_40px_rgba(7,94,84,0.12)] dark:bg-[#111B21] sm:p-9">
        <div className="mb-7 flex items-center gap-3">
          <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-wa-tint text-wa-teal-dark">
            <ClipboardList className="h-6 w-6" aria-hidden="true" />
          </span>
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.16em] text-wa-teal">
              Worker access
            </p>
            <h1 className="text-xl font-bold text-ink sm:text-2xl">
              Sign in to your workspace
            </h1>
          </div>
        </div>

        <p className="mb-6 text-sm leading-6 text-muted">
          Enter the phone number registered to your Worker account. We'll send
          a one-time code after WhatsApp confirmation if the account is eligible.
        </p>

        {loginNotice && (
          <p
            className="mb-4 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900"
            role="status"
          >
            {loginNotice}
          </p>
        )}
        {error && (
          <p
            className="mb-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800"
            role="alert"
          >
            {error}
          </p>
        )}

        <form className="space-y-5" onSubmit={handleSubmit}>
          <label className="block text-sm font-semibold text-body">
            Phone number
            <span className="relative mt-2 block">
              <Phone
                className="pointer-events-none absolute left-4 top-1/2 h-5 w-5 -translate-y-1/2 text-muted"
                aria-hidden="true"
              />
              <input
                aria-label="Phone number"
                className={`${INPUT_CLASS} pl-12`}
                type="tel"
                autoComplete="tel"
                inputMode="tel"
                placeholder="+1 202 555 0123"
                maxLength={24}
                value={phoneNumber}
                onInput={(event) => {
                  setPhoneNumber(event.target.value);
                  setError("");
                }}
              />
            </span>
          </label>

          <button
            type="submit"
            className={PRIMARY_BUTTON_CLASS}
            disabled={submitting}
          >
            {submitting ? "Requesting code..." : "Request OTP"}
            {!submitting && (
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            )}
          </button>
        </form>

        <p className="mt-6 text-center text-xs leading-5 text-muted">
          Your code is private. Never share it with anyone.
        </p>
      </section>
    </main>
  );
}
