import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  MapPin,
  Image as ImageIcon,
  Mic,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import ComplaintMediaPreview from "../components/ComplaintMediaPreview";
import ComplaintAudioPlayer from "../components/ComplaintAudioPlayer";
import ComplaintWorkerAssignmentPanel from "../components/ComplaintWorkerAssignmentPanel";
import ComplaintStatusBadge from "../components/ComplaintStatusBadge";
import {
  fetchComplaintDetail,
  fetchComplaintStatusHistory,
  updateComplaintStatus,
} from "../services/adminApi";
import {
  getTimelineFallback,
  getTimelineItemLayout,
  getTimelineStatuses,
  sortConversationTimeline,
  shouldRenderTimelineCaption,
} from "../utils/conversationTimeline";
import { isAvailableInboundAudio } from "../utils/complaintAudio.js";
import {
  buildGoogleMapsUrl,
  formatLocationCoordinate,
  getLocationDisplayLabel,
} from "../utils/locationDisplay.js";
import { formatWhatsAppPhoneNumber } from "../utils/phoneDisplay.js";
import {
  getAvailableComplaintStatuses,
  getComplaintStatusLabel,
  isCurrentStatusUpdateRequest,
  getSelectedComplaintStatus,
} from "../utils/complaintStatus.js";

export function ComplaintCustomerIdentity({ customerName, whatsappNumber }) {
  return (
    <p className="text-sm text-muted">
      <span>{customerName}</span>
      {customerName !== whatsappNumber && (
        <span> • {formatWhatsAppPhoneNumber(whatsappNumber)}</span>
      )}
    </p>
  );
}

export function ComplaintStatusControls({
  status,
  selectedStatus,
  saving,
  onStatusChange,
  onRequestUpdate,
}) {
  const statuses = getAvailableComplaintStatuses(status);
  const nextStatuses = statuses.slice(1);

  if (nextStatuses.length === 0) {
    return (
      <div aria-labelledby="complaint-status-label">
        <span
          id="complaint-status-label"
          className="mb-1.5 block text-xs font-medium text-muted"
        >
          Status
        </span>
        <p className="text-sm text-ink">{getComplaintStatusLabel(status)}</p>
      </div>
    );
  }

  return (
    <div className="flex items-center gap-2">
      <label
        htmlFor="complaint-status"
        className="sr-only"
      >
        Complaint status
      </label>
      <select
        id="complaint-status"
        aria-label="Complaint status"
        value={selectedStatus}
        onChange={(event) => onStatusChange(event.target.value)}
        className="rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink outline-none transition duration-150 focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
      >
        {statuses.map((value) => (
          <option key={value} value={value}>
            {getComplaintStatusLabel(value)}
          </option>
        ))}
      </select>
      <button
        type="button"
        disabled={saving || !nextStatuses.includes(selectedStatus)}
        onClick={onRequestUpdate}
        className="rounded-lg bg-wa-teal px-4 py-2 text-sm font-semibold text-white transition duration-150 hover:bg-wa-teal-dark disabled:cursor-not-allowed disabled:opacity-50"
      >
        Update Status
      </button>
    </div>
  );
}

export function ComplaintStatusHistorySection({
  items,
  loading,
  error,
}) {
  return (
    <section
      aria-labelledby="complaint-status-history-title"
      className="rounded-xl border border-line bg-white p-5 shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21]"
    >
      <h3
        id="complaint-status-history-title"
        className="mb-5 text-base font-semibold text-ink"
      >
        Complaint Status History
      </h3>

      {loading ? (
        <p role="status" className="text-sm text-muted">
          Loading status history...
        </p>
      ) : error ? (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          {error}
        </p>
      ) : items.length === 0 ? (
        <p className="text-sm text-muted">No status changes recorded yet.</p>
      ) : (
        <ol className="relative ml-1 border-l-2 border-line pl-5">
          {items.map((item) => {
            const changedBy =
              typeof item.changed_by_admin_name === "string" &&
              item.changed_by_admin_name.trim()
                ? item.changed_by_admin_name.trim()
                : "Unknown admin";

            return (
              <li
                key={item.id}
                className="relative pb-6 last:pb-0"
              >
                <span
                  aria-hidden="true"
                  className="absolute -left-[27px] top-1.5 h-3 w-3 rounded-full border-2 border-white bg-wa-teal ring-2 ring-wa-teal/20 dark:border-[#111B21]"
                />
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <ComplaintStatusBadge status={item.old_status} />
                    <ArrowRight
                      className="h-4 w-4 text-muted"
                      aria-hidden="true"
                    />
                    <ComplaintStatusBadge status={item.new_status} />
                  </div>
                  <p className="text-sm text-body">
                    Changed by: <span className="font-medium text-ink">{changedBy}</span>
                  </p>
                  <time
                    dateTime={item.created_at}
                    className="block text-xs text-muted"
                  >
                    {new Date(item.created_at).toLocaleString()}
                  </time>
                  {item.remarks && (
                    <p className="text-sm text-muted">
                      Remarks: {item.remarks}
                    </p>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}

export function ComplaintRoutingInformation({ complaint }) {
  return (
    <section
      aria-labelledby="complaint-routing-information-title"
      className="rounded-xl border border-line bg-white p-5 shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21]"
    >
      <h3
        id="complaint-routing-information-title"
        className="text-base font-semibold text-ink"
      >
        Complaint routing
      </h3>
      <dl className="mt-3 grid gap-3 text-sm sm:grid-cols-3">
        <div>
          <dt className="text-muted">Department</dt>
          <dd className="mt-1 font-medium text-ink">
            {complaint.department_name || "Unclassified"}
          </dd>
        </div>
        <div>
          <dt className="text-muted">Category</dt>
          <dd className="mt-1 font-medium text-ink">
            {complaint.category_name || "Not classified"}
          </dd>
        </div>
        <div>
          <dt className="text-muted">Responsible Admin</dt>
          <dd className="mt-1 font-medium text-ink">
            {complaint.assigned_admin_name || "Unassigned"}
          </dd>
        </div>
      </dl>
    </section>
  );
}

export default function ComplaintDetailPage({ complaintId, onBack }) {
  const { token, logout, admin } = useAuth();
  const isDepartmentAdmin = admin?.role === "ADMIN";
  const [detail, setDetail] = useState(null);
  const [detailError, setDetailError] = useState("");
  const [detailRequestVersion, setDetailRequestVersion] = useState(0);
  const [loading, setLoading] = useState(true);
  const [statusHistory, setStatusHistory] = useState([]);
  const [statusHistoryLoading, setStatusHistoryLoading] = useState(true);
  const [statusHistoryError, setStatusHistoryError] = useState("");
  const [statusSelection, setStatusSelection] = useState(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [statusUpdateError, setStatusUpdateError] = useState("");
  const [toast, setToast] = useState("");
  const savingRef = useRef(false);
  const activeComplaintViewRef = useRef(null);
  const activeStatusRequestRef = useRef(null);
  const selectedStatus = detail
    ? getSelectedComplaintStatus(
        statusSelection,
        complaintId,
        detail.status
      )
    : "";

  useLayoutEffect(() => {
    const view = {};
    activeComplaintViewRef.current = view;
    setSaving(false);

    return () => {
      if (activeComplaintViewRef.current === view) {
        activeComplaintViewRef.current = null;
      }
    };
  }, [complaintId, token]);

  useEffect(() => {
    let active = true;
    setDetail(null);
    setDetailError("");
    setLoading(true);
    setStatusSelection(null);
    setConfirmOpen(false);
    setStatusUpdateError("");
    fetchComplaintDetail(token, complaintId)
      .then((res) => {
        if (active) {
          setDetail(res);
          setStatusSelection({ complaintId, status: res.status });
        }
      })
      .catch((err) => {
        if (!active) return;
        if (err.message === "UNAUTHORIZED") {
          logout();
        } else {
          setDetailError("Unable to load complaint details. Please retry.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [token, complaintId, detailRequestVersion, logout]);

  useEffect(() => {
    if (!detail) return undefined;
    let active = true;
    setStatusHistoryLoading(true);
    setStatusHistoryError("");
    fetchComplaintStatusHistory(token, complaintId)
      .then((res) => {
        if (active) setStatusHistory(res.items);
      })
      .catch((err) => {
        if (!active) return;
        if (err.message === "UNAUTHORIZED") logout();
        setStatusHistoryError(err.message);
      })
      .finally(() => {
        if (active) setStatusHistoryLoading(false);
      });
    return () => {
      active = false;
    };
  }, [token, complaintId, detail?.status, logout]);

  async function handleConfirmStatus() {
    if (
      savingRef.current ||
      !detail ||
      !getAvailableComplaintStatuses(detail.status)
        .slice(1)
        .includes(selectedStatus)
    ) {
      return;
    }

    const request = { view: activeComplaintViewRef.current };
    activeStatusRequestRef.current = request;
    savingRef.current = true;
    setSaving(true);
    setStatusUpdateError("");
    try {
      const updated = await updateComplaintStatus(
        token,
        complaintId,
        selectedStatus
      );
      if (
        !isCurrentStatusUpdateRequest(
          request,
          activeStatusRequestRef.current,
          activeComplaintViewRef.current
        )
      ) {
        return;
      }

      setDetail((prev) => ({ ...prev, status: updated.status }));
      setStatusSelection({ complaintId, status: updated.status });
      setConfirmOpen(false);
      setToast(`Status updated to ${getComplaintStatusLabel(updated.status)}`);
      setTimeout(() => {
        if (
          isCurrentStatusUpdateRequest(
            request,
            activeStatusRequestRef.current,
            activeComplaintViewRef.current
          )
        ) {
          setToast("");
        }
      }, 3000);
    } catch (error) {
      if (
        isCurrentStatusUpdateRequest(
          request,
          activeStatusRequestRef.current,
          activeComplaintViewRef.current
        )
      ) {
        if (error.message === "UNAUTHORIZED") {
          logout();
        } else {
          setStatusUpdateError(
            "Unable to update complaint status. Please try again."
          );
        }
      }
    } finally {
      savingRef.current = false;
      if (
        isCurrentStatusUpdateRequest(
          request,
          activeStatusRequestRef.current,
          activeComplaintViewRef.current
        )
      ) {
        setSaving(false);
      }
    }
  }

  if (loading) {
    return (
      <div className="animate-pulse space-y-4">
        <div className="h-16 rounded-xl bg-white dark:bg-[#111B21]" />
        <div className="h-96 rounded-xl bg-white dark:bg-[#111B21]" />
      </div>
    );
  }

  if (!detail) {
    return (
      <div
        role="alert"
        className="rounded-xl border border-red-200 bg-red-50 p-5 text-sm text-red-800 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-200"
      >
        <p>{detailError || "Complaint details are unavailable."}</p>
        <button
          type="button"
          onClick={() =>
            setDetailRequestVersion((version) => version + 1)
          }
          className="mt-3 rounded-lg border border-current px-3 py-2 font-semibold"
        >
          Retry complaint details
        </button>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {toast && (
        <div className="fixed bottom-5 right-5 z-50 rounded-lg bg-wa-teal-dark px-4 py-3 text-sm font-medium text-white shadow-[0_10px_30px_rgba(0,0,0,0.12)]">
          {toast}
        </div>
      )}

      {/* Header Card */}
      <div className="flex flex-col gap-4 rounded-xl border border-line bg-white p-5 shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21] sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={onBack}
            className="rounded-lg border border-line bg-white p-2 text-body transition duration-150 hover:bg-gray-50 dark:bg-[#182229] dark:hover:bg-white/10"
            aria-label="Back to complaints"
          >
            <ArrowLeft className="h-4 w-4" />
          </button>
          <div>
            <h2 className="text-lg font-semibold text-ink">
              {detail.complaint_number}
            </h2>
            <ComplaintCustomerIdentity
              customerName={detail.customer_name}
              whatsappNumber={detail.whatsapp_number}
            />
          </div>
        </div>

        {isDepartmentAdmin && (
          <ComplaintStatusControls
            status={detail.status}
            selectedStatus={selectedStatus}
            saving={saving}
            onStatusChange={(status) => {
              setStatusUpdateError("");
              setStatusSelection({ complaintId, status })
            }}
            onRequestUpdate={() => {
              setStatusUpdateError("");
              setConfirmOpen(true);
            }}
          />
        )}
      </div>

      <ComplaintRoutingInformation complaint={detail} />

      {isDepartmentAdmin && (
        <ComplaintWorkerAssignmentPanel
          key={complaintId}
          complaint={{ ...detail, id: complaintId }}
        />
      )}

      <ComplaintStatusHistorySection
        items={statusHistory}
        loading={statusHistoryLoading}
        error={statusHistoryError}
      />

      {/* WhatsApp Chat View */}
      <div className="rounded-xl border border-line bg-[#EFEAE2] p-5 shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#0B141A]">
        <div className="space-y-3">
          {sortConversationTimeline(detail.timeline || []).map((msg) => {
            const fallback = getTimelineFallback(msg);
            const layout = getTimelineItemLayout(msg);
            const statuses = getTimelineStatuses(msg);
            const locationAddress =
              typeof msg.location_address === "string"
                ? msg.location_address.trim()
                : "";
            const locationLabel = getLocationDisplayLabel(
              msg.location_name,
              locationAddress
            );
            const latitude = formatLocationCoordinate(
              msg.latitude,
              "latitude"
            );
            const longitude = formatLocationCoordinate(
              msg.longitude,
              "longitude"
            );
            const mapsUrl = buildGoogleMapsUrl(
              msg.latitude,
              msg.longitude
            );
            return (
              <div
                key={`${msg.direction}:${msg.id}`}
                className={`flex ${layout.alignment}`}
              >
                <div
                  className={`max-w-lg rounded-xl px-4 py-3 text-sm shadow-sm ${layout.bubble}`}
                >
                  <p className="mb-1 text-xs font-semibold opacity-75">
                    {msg.sender_label}
                  </p>
                  {msg.text && (
                    <p className="whitespace-pre-wrap">{msg.text}</p>
                  )}
                  {msg.message_type === "IMAGE" && (
                    <>
                      <div className="mt-1 flex items-center gap-2 text-xs text-wa-teal dark:text-wa-green">
                        <ImageIcon className="h-4 w-4" />
                        <span>
                          Image attachment ({msg.media_mime_type || "image"})
                        </span>
                      </div>
                      {msg.direction === "INBOUND" && (
                        <ComplaintMediaPreview message={msg} token={token} />
                      )}
                    </>
                  )}
                  {msg.message_type === "AUDIO" && (
                    isAvailableInboundAudio(msg) ? (
                      <ComplaintAudioPlayer message={msg} token={token} />
                    ) : (
                      <div className="mt-1 flex items-center gap-2 text-xs text-wa-teal dark:text-wa-green">
                        <Mic className="h-4 w-4" />
                        <span>
                          Audio message ({msg.media_mime_type || "audio"})
                        </span>
                      </div>
                    )
                  )}
                  {shouldRenderTimelineCaption(msg) && (
                    <p className="mt-1 whitespace-pre-wrap">{msg.caption}</p>
                  )}
                  {msg.message_type === "LOCATION" && (
                    <div className="mt-1 flex min-w-0 items-start gap-2 text-sm text-wa-teal dark:text-wa-green">
                      <MapPin
                        className="mt-0.5 h-4 w-4 shrink-0"
                        aria-hidden="true"
                      />
                      <div className="min-w-0 space-y-1">
                        <p className="break-words font-medium">
                          {locationLabel}
                        </p>
                        {locationAddress &&
                          locationAddress !== locationLabel && (
                            <p className="break-words text-xs text-muted">
                              {locationAddress}
                            </p>
                          )}
                        {(latitude || longitude) && (
                          <div className="flex flex-wrap gap-x-3 text-xs text-muted">
                            {latitude && <span>Latitude: {latitude}</span>}
                            {longitude && <span>Longitude: {longitude}</span>}
                          </div>
                        )}
                        {mapsUrl && (
                          <a
                            href={mapsUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-block text-xs font-medium underline"
                          >
                            Open in Google Maps
                          </a>
                        )}
                      </div>
                    </div>
                  )}
                  {msg.interactive_buttons?.length > 0 && (
                    <div className="mt-2 space-y-1">
                      {msg.interactive_buttons.map((button, index) => (
                        <p
                          key={`${button.id || button.title || "button"}-${index}`}
                          className="rounded-md border border-current/20 px-2 py-1 text-xs"
                        >
                          {button.title || button.id}
                        </p>
                      ))}
                    </div>
                  )}
                  {Array.isArray(msg.interactive_list?.rows) && (
                    <div className="mt-2 space-y-1">
                      <p className="text-xs font-medium">
                        {msg.interactive_list.header_title || "List message"}
                      </p>
                      {msg.interactive_list.rows.map((row, index) => (
                        <div
                          key={`${row.id || row.title || "row"}-${index}`}
                          className="rounded-md border border-current/20 px-2 py-1 text-xs"
                        >
                          <p>{row.title || row.id}</p>
                          {row.description && (
                            <p className="opacity-75">{row.description}</p>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                  {fallback && (
                    <p className="text-sm text-muted">{fallback}</p>
                  )}
                  {statuses.length > 0 && (
                    <div className="mt-2 space-y-0.5 text-xs opacity-75">
                      {statuses.map((messageStatus) => (
                        <p key={messageStatus}>{messageStatus}</p>
                      ))}
                    </div>
                  )}
                  <p className="mt-1.5 text-right text-[11px] opacity-70">
                    {new Date(msg.effective_timestamp).toLocaleString()}
                  </p>
                </div>
              </div>
            );
          })}
          {(!detail.timeline || detail.timeline.length === 0) && (
            <p className="py-8 text-center text-sm text-muted">
              No conversation messages yet.
            </p>
          )}
        </div>
      </div>

      {/* Confirmation Modal */}
      {confirmOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-sm rounded-xl border border-line bg-white p-6 shadow-[0_10px_30px_rgba(0,0,0,0.12)] dark:bg-[#111B21]">
            <h3 className="text-base font-semibold text-ink">
              Confirm Status Update
            </h3>
            <p className="mt-2 text-sm text-muted">
              Change status of{" "}
              <span className="font-semibold text-ink">
                {detail.complaint_number}
              </span>{" "}
              to{" "}
              <span className="font-semibold text-ink">
                {getComplaintStatusLabel(selectedStatus)}
              </span>
              ?
            </p>
            {statusUpdateError && (
              <p
                role="alert"
                className="mt-3 text-sm text-red-700 dark:text-red-300"
              >
                {statusUpdateError}
              </p>
            )}
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => {
                  setConfirmOpen(false);
                  setStatusUpdateError("");
                }}
                className="rounded-lg border border-line bg-white px-4 py-2 text-sm font-medium text-body transition duration-150 hover:bg-gray-50 dark:bg-[#182229] dark:hover:bg-white/10"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={saving}
                onClick={handleConfirmStatus}
                className="rounded-lg bg-wa-teal px-4 py-2 text-sm font-semibold text-white transition duration-150 hover:bg-wa-teal-dark disabled:opacity-50"
              >
                {saving ? "Updating..." : "Confirm"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
