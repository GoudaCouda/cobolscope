import type { UnitLoader } from "../state/unitLoader";
import type { UnitPayload } from "../types/portal";

export interface PortalShellOptions {
  unitLoader: UnitLoader;
  isSandboxMode: () => boolean;
  onRetryProgram: (programId: string) => void;
}

export interface PortalShell {
  hideAllViews: () => void;
  showBlankState: () => void;
  showNativeGraph: () => void;
  showNativeDict: () => void;
  showNativeJcl: () => void;
  showSourceView: () => void;
  showLiveDrawer: () => void;
  showErrorMessage: (
    title: string,
    text: string,
    trace: string | null,
    retryProgramId?: string,
  ) => void;
  mountNativeArtifact: (
    unitKey: string,
    unitDataUrl: string,
    isStillActive: () => boolean,
    tryMount: (payload: UnitPayload) => boolean,
  ) => void;
  getNativeGraphEl: () => HTMLElement | null;
  getNativeDictEl: () => HTMLElement | null;
  getNativeJclEl: () => HTMLElement | null;
}

export function createPortalShell(options: PortalShellOptions): PortalShell {
  const { unitLoader, isSandboxMode, onRetryProgram } = options;

  const blankStateEl = document.getElementById("blank-state-container");
  const nativeGraphEl = document.getElementById("native-graph-view");
  const nativeDictEl = document.getElementById("native-dict-view");
  const nativeJclEl = document.getElementById("native-jcl-view");
  const sourceContainer = document.getElementById("source-container");
  const messageContainer = document.getElementById("message-container");
  const messageTitle = document.getElementById("message-title");
  const messageText = document.getElementById("message-text");
  const messageTrace = document.getElementById("message-trace");
  const liveDrawerEl = document.getElementById("live-workspace-drawer");

  function hideAllViews(): void {
    if (nativeGraphEl) nativeGraphEl.style.display = "none";
    if (nativeDictEl) nativeDictEl.style.display = "none";
    if (nativeJclEl) nativeJclEl.style.display = "none";
    if (sourceContainer) sourceContainer.style.display = "none";
    if (messageContainer) messageContainer.style.display = "none";
    if (liveDrawerEl) liveDrawerEl.style.display = "none";
  }

  function showErrorMessage(
    title: string,
    text: string,
    trace: string | null,
    retryProgramId?: string,
  ): void {
    hideAllViews();
    if (blankStateEl) blankStateEl.style.display = "none";
    if (messageContainer) messageContainer.style.display = "flex";
    if (messageTitle) messageTitle.textContent = title;
    if (messageText) messageText.textContent = text;
    if (messageTrace) {
      if (trace) {
        messageTrace.style.display = "block";
        messageTrace.textContent = trace;
      } else {
        messageTrace.style.display = "none";
      }
    }
    const card = document.getElementById("message-card");
    const existingBtn = document.getElementById("message-retry-btn");
    if (existingBtn) existingBtn.remove();
    if (card && retryProgramId && isSandboxMode()) {
      const btn = document.createElement("button");
      btn.id = "message-retry-btn";
      btn.type = "button";
      btn.className = "btn-primary";
      btn.style.marginTop = "14px";
      btn.textContent = "Fix in Manage Files →";
      btn.onclick = () => onRetryProgram(retryProgramId);
      card.appendChild(btn);
    }
  }

  function mountNativeArtifact(
    unitKey: string,
    unitDataUrl: string,
    isStillActive: () => boolean,
    tryMount: (payload: UnitPayload) => boolean,
  ): void {
    unitLoader.loadUnit(unitKey, unitDataUrl).then((payload) => {
      if (!isStillActive()) return;
      if (payload) {
        try {
          if (tryMount(payload)) return;
        } catch (err) {
          console.error(`Failed to mount native artifact for ${unitKey}:`, err);
          hideAllViews();
        }
      }
      showErrorMessage(
        "Unable to Render View",
        `Could not render the requested native view for ${unitKey}.`,
        null,
      );
    });
  }

  return {
    hideAllViews,
    showBlankState: () => {
      hideAllViews();
      if (blankStateEl) blankStateEl.style.display = "flex";
    },
    showNativeGraph: () => {
      hideAllViews();
      if (blankStateEl) blankStateEl.style.display = "none";
      if (nativeGraphEl) nativeGraphEl.style.display = "flex";
    },
    showNativeDict: () => {
      hideAllViews();
      if (blankStateEl) blankStateEl.style.display = "none";
      if (nativeDictEl) nativeDictEl.style.display = "flex";
    },
    showNativeJcl: () => {
      hideAllViews();
      if (blankStateEl) blankStateEl.style.display = "none";
      if (nativeJclEl) nativeJclEl.style.display = "flex";
    },
    showSourceView: () => {
      hideAllViews();
      if (blankStateEl) blankStateEl.style.display = "none";
      if (sourceContainer) sourceContainer.style.display = "flex";
    },
    showLiveDrawer: () => {
      hideAllViews();
      if (blankStateEl) blankStateEl.style.display = "none";
      if (liveDrawerEl) liveDrawerEl.style.display = "flex";
    },
    showErrorMessage,
    mountNativeArtifact,
    getNativeGraphEl: () => nativeGraphEl,
    getNativeDictEl: () => nativeDictEl,
    getNativeJclEl: () => nativeJclEl,
  };
}
