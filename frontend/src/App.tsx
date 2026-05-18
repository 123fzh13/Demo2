import {
  AlertCircle,
  Check,
  ChevronRight,
  Clock3,
  Circle,
  Clipboard,
  FileText,
  History,
  Image,
  KeyRound,
  Loader2,
  Lock,
  LogOut,
  Play,
  RefreshCw,
  RotateCcw,
  Save,
  Server,
  Sparkles,
  User,
  X
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";

type Stage =
  | "starting"
  | "topic_selection"
  | "draft_review"
  | "image_generation"
  | "completed"
  | "running";

type AvailableAction = {
  action: "select_topic" | "save_article" | "approve" | "reject" | "continue";
  label: string;
  required_fields: string[];
};

type VisualItem = {
  index: number;
  prompt: string;
  image_url: string;
};

type WorkflowResponse = {
  thread_id: string;
  status: string;
  stage: Stage;
  message: string;
  next: string[];
  is_completed: boolean;
  available_actions: AvailableAction[];
  data: {
    topic_direction: string;
    topics: string[];
    selected_topic: string;
    article: {
      content: string;
      preview: string;
      length: number;
    };
    review: {
      decision: string;
      feedback: string;
    };
    visuals: VisualItem[];
    image_urls: string[];
    assets: {
      article_url: string;
      visual_prompts_url: string;
      manifest_url: string;
      image_source_urls: string[];
    };
  };
  state: Record<string, unknown>;
  generated_topics?: string[];
};

type WorkflowThreadSummary = {
  thread_id: string;
  title: string;
  stage: Stage;
  status: string;
  message: string;
  next: string[];
  is_completed: boolean;
  available_actions: AvailableAction[];
  updated_at: string | null;
  checkpoint_count: number;
  topic_direction: string;
  selected_topic: string;
  article_preview: string;
  article_length: number;
  review_decision: string;
  visual_count: number;
  image_count: number;
};

type WorkflowThreadsResponse = {
  items: WorkflowThreadSummary[];
  total: number;
  persistence: string;
  message?: string;
};

type HealthResponse = {
  status: string;
  mode: string;
  text_llm: string;
  image_generation: string;
};

type AuthUser = {
  id: number;
  username: string;
  created_at: string;
};

type AuthResponse = {
  user: AuthUser;
};

type AuthMode = "login" | "register";

const STORAGE_THREAD_ID = "ai-content-workbench-thread-id";

const stages: Array<{ key: Stage; label: string }> = [
  { key: "topic_selection", label: "选题" },
  { key: "draft_review", label: "草稿" },
  { key: "image_generation", label: "配图" },
  { key: "completed", label: "完成" }
];

const stageLabels: Record<Stage, string> = {
  starting: "启动中",
  topic_selection: "选题",
  draft_review: "审稿",
  image_generation: "配图",
  completed: "完成",
  running: "运行中"
};

function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [currentUser, setCurrentUser] = useState<AuthUser | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [authMode, setAuthMode] = useState<AuthMode>("login");
  const [authUsername, setAuthUsername] = useState("");
  const [authPassword, setAuthPassword] = useState("");
  const [authLoading, setAuthLoading] = useState<string | null>(null);
  const [authMessage, setAuthMessage] = useState("");
  const [changePasswordOpen, setChangePasswordOpen] = useState(false);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [workflow, setWorkflow] = useState<WorkflowResponse | null>(null);
  const [threads, setThreads] = useState<WorkflowThreadSummary[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [topicDirection, setTopicDirection] = useState(
    "面向 Python 工程师的 LangGraph Human-in-the-loop 实战"
  );
  const [articleDraft, setArticleDraft] = useState("");
  const [savedArticle, setSavedArticle] = useState("");
  const [reviewFeedback, setReviewFeedback] = useState("");
  const [activeArticleTab, setActiveArticleTab] = useState<"edit" | "preview">("edit");
  const [showDebug, setShowDebug] = useState(false);
  const [loading, setLoading] = useState<string | null>(null);
  const [error, setError] = useState("");
  const continuingThreadRef = useRef<string | null>(null);

  const hasUnsavedArticle = workflow?.stage === "draft_review" && articleDraft !== savedArticle;
  const canApprove = workflow?.stage === "draft_review" && !hasUnsavedArticle && !loading;

  useEffect(() => {
    void bootstrap();
  }, []);

  useEffect(() => {
    const content = workflow?.data.article.content ?? "";
    setArticleDraft(content);
    setSavedArticle(content);
    if (workflow?.stage === "completed") {
      setActiveArticleTab("preview");
    }
  }, [workflow?.thread_id, workflow?.data.article.content, workflow?.stage]);

  useEffect(() => {
    if (workflow?.stage !== "image_generation") {
      continuingThreadRef.current = null;
      return;
    }
    if (continuingThreadRef.current === workflow.thread_id) {
      return;
    }
    continuingThreadRef.current = workflow.thread_id;
    if (!loading) {
      void continueWorkflow();
    }
  }, [workflow?.stage, workflow?.thread_id]);

  const currentStageIndex = useMemo(() => {
    if (!workflow) return -1;
    const index = stages.findIndex((stage) => stage.key === workflow.stage);
    if (workflow.stage === "running" || workflow.stage === "starting") return 0;
    return index;
  }, [workflow]);

  async function bootstrap() {
    void refreshHealth();
    try {
      const data = await requestJson<AuthResponse>("/api/v1/auth/me");
      setCurrentUser(data.user);
      setAuthChecked(true);
      await loadThreadHistory();
      const lastThreadId = localStorage.getItem(STORAGE_THREAD_ID);
      if (lastThreadId) {
        await loadWorkflow(lastThreadId);
      }
    } catch (err) {
      setAuthChecked(true);
      resetSessionState();
      const message = errorMessage(err);
      if (!isAuthError(err) && message) {
        setAuthMessage(message);
      }
    }
  }

  async function refreshHealth() {
    try {
      const response = await fetch("/health");
      if (!response.ok) throw new Error(`健康检查失败：${response.status}`);
      setHealth(await response.json());
    } catch (err) {
      handleApiError(err);
    }
  }

  async function loadThreadHistory() {
    setHistoryLoading(true);
    try {
      const data = await requestJson<WorkflowThreadsResponse>("/api/v1/workflow/threads?limit=80");
      setThreads(data.items);
    } catch (err) {
      if (isAuthError(err)) {
        handleApiError(err);
        return;
      }
      const message = errorMessage(err);
      if (!message.includes("历史记录需要启用")) {
        setError(message);
      }
    } finally {
      setHistoryLoading(false);
    }
  }

  async function loadWorkflow(threadId: string) {
    if (hasUnsavedArticle && !window.confirm("当前文章有未保存修改，切换历史记录会丢弃本地改动。继续切换？")) {
      return;
    }
    setLoading("state");
    setError("");
    try {
      const data = await requestJson<WorkflowResponse>(`/api/v1/workflow/state/${threadId}`);
      applyWorkflow(data);
      void loadThreadHistory();
    } catch (err) {
      localStorage.removeItem(STORAGE_THREAD_ID);
      if (isAuthError(err)) {
        handleApiError(err);
        return;
      }
      const message = errorMessage(err);
      if (!message.includes("不存在") && !message.includes("404")) {
        setError(message);
      }
    } finally {
      setLoading(null);
    }
  }

  async function startWorkflow() {
    const value = topicDirection.trim();
    if (!value) {
      setError("请输入内容方向");
      return;
    }
    setLoading("start");
    setError("");
    try {
      const data = await requestJson<WorkflowResponse>("/api/v1/workflow/start", {
        method: "POST",
        body: JSON.stringify({ topic_direction: value })
      });
      applyWorkflow(data);
      void loadThreadHistory();
      setReviewFeedback("");
    } catch (err) {
      continuingThreadRef.current = null;
      handleApiError(err);
    } finally {
      setLoading(null);
    }
  }

  async function selectTopic(topic: string) {
    if (!workflow) return;
    setLoading("select_topic");
    setError("");
    try {
      const data = await resumeWorkflow(workflow.thread_id, {
        action: "select_topic",
        data: { selected_topic: topic }
      });
      applyWorkflow(data);
      void loadThreadHistory();
      setActiveArticleTab("edit");
    } catch (err) {
      handleApiError(err);
    } finally {
      setLoading(null);
    }
  }

  async function saveArticle() {
    if (!workflow) return;
    setLoading("save_article");
    setError("");
    try {
      const data = await resumeWorkflow(workflow.thread_id, {
        action: "save_article",
        data: { article_content: articleDraft }
      });
      applyWorkflow(data);
      void loadThreadHistory();
    } catch (err) {
      handleApiError(err);
    } finally {
      setLoading(null);
    }
  }

  async function approveArticle() {
    if (!workflow || !canApprove) return;
    setLoading("approve");
    setError("");
    try {
      const data = await resumeWorkflow(workflow.thread_id, {
        action: "approve",
        data: {}
      });
      applyWorkflow(data);
      void loadThreadHistory();
      setActiveArticleTab("preview");
    } catch (err) {
      handleApiError(err);
    } finally {
      setLoading(null);
    }
  }

  async function rejectArticle() {
    if (!workflow) return;
    const feedback = reviewFeedback.trim();
    if (!feedback) {
      setError("请输入驳回意见");
      return;
    }
    setLoading("reject");
    setError("");
    try {
      const data = await resumeWorkflow(workflow.thread_id, {
        action: "reject",
        data: { review_feedback: feedback }
      });
      applyWorkflow(data);
      void loadThreadHistory();
      setReviewFeedback("");
      setActiveArticleTab("edit");
    } catch (err) {
      handleApiError(err);
    } finally {
      setLoading(null);
    }
  }

  async function continueWorkflow() {
    if (!workflow) return;
    setLoading("continue");
    setError("");
    try {
      const data = await resumeWorkflow(workflow.thread_id, {
        action: "continue",
        data: {}
      });
      applyWorkflow(data);
      void loadThreadHistory();
      if (data.stage === "completed") {
        setActiveArticleTab("preview");
      }
    } catch (err) {
      handleApiError(err);
    } finally {
      setLoading(null);
    }
  }

  async function persistAssets() {
    if (!workflow) return;
    setLoading("persist_assets");
    setError("");
    try {
      const data = await requestJson<WorkflowResponse>(
        `/api/v1/workflow/persist/${workflow.thread_id}`,
        { method: "POST" }
      );
      applyWorkflow(data);
      void loadThreadHistory();
    } catch (err) {
      handleApiError(err);
    } finally {
      setLoading(null);
    }
  }

  async function submitAuth(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const username = authUsername.trim();
    if (!username || !authPassword) {
      setAuthMessage("请输入用户名和密码");
      return;
    }
    setAuthLoading(authMode);
    setAuthMessage("");
    setError("");
    try {
      const data = await requestJson<AuthResponse>(`/api/v1/auth/${authMode}`, {
        method: "POST",
        body: JSON.stringify({ username, password: authPassword })
      });
      setCurrentUser(data.user);
      setAuthPassword("");
      setAuthMessage("");
      await loadThreadHistory();
      const lastThreadId = localStorage.getItem(STORAGE_THREAD_ID);
      if (lastThreadId) {
        await loadWorkflow(lastThreadId);
      }
    } catch (err) {
      setAuthMessage(errorMessage(err));
    } finally {
      setAuthLoading(null);
    }
  }

  async function logout() {
    setAuthLoading("logout");
    try {
      await requestJson<{ message: string }>("/api/v1/auth/logout", { method: "POST" });
    } catch {
      // 即使服务端已失效，本地也要退出。
    } finally {
      resetSessionState();
      setAuthMode("login");
      setAuthMessage("已退出登录");
      setAuthLoading(null);
    }
  }

  async function changePassword(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!currentPassword || !newPassword) {
      setAuthMessage("请输入当前密码和新密码");
      return;
    }
    setAuthLoading("change-password");
    setAuthMessage("");
    try {
      await requestJson<{ message: string }>("/api/v1/auth/change-password", {
        method: "POST",
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword
        })
      });
      resetSessionState();
      setChangePasswordOpen(false);
      setCurrentPassword("");
      setNewPassword("");
      setAuthMode("login");
      setAuthMessage("密码已修改，请重新登录");
    } catch (err) {
      if (isAuthError(err)) {
        handleApiError(err);
      } else {
        setAuthMessage(errorMessage(err));
      }
    } finally {
      setAuthLoading(null);
    }
  }

  async function copyArticle() {
    if (!articleDraft) return;
    await navigator.clipboard.writeText(articleDraft);
  }

  function resetSessionState() {
    localStorage.removeItem(STORAGE_THREAD_ID);
    setCurrentUser(null);
    setWorkflow(null);
    setThreads([]);
    setArticleDraft("");
    setSavedArticle("");
    setReviewFeedback("");
    setError("");
    setActiveArticleTab("edit");
    continuingThreadRef.current = null;
  }

  function handleApiError(err: unknown) {
    const message = errorMessage(err);
    if (isAuthError(err)) {
      resetSessionState();
      setAuthMode("login");
      setAuthMessage(message);
      return;
    }
    setError(message);
  }

  function resetWorkflow() {
    localStorage.removeItem(STORAGE_THREAD_ID);
    setWorkflow(null);
    setArticleDraft("");
    setSavedArticle("");
    setReviewFeedback("");
    setError("");
    setActiveArticleTab("edit");
  }

  function applyWorkflow(data: WorkflowResponse) {
    setWorkflow(data);
    localStorage.setItem(STORAGE_THREAD_ID, data.thread_id);
  }

  if (!authChecked) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-mist">
        <div className="flex items-center gap-3 rounded-lg border border-line bg-white px-5 py-4 text-sm text-slate-600">
          <Loader2 className="animate-spin text-accent" size={18} />
          正在检查登录状态
        </div>
      </div>
    );
  }

  if (!currentUser) {
    return (
      <AuthScreen
        mode={authMode}
        username={authUsername}
        password={authPassword}
        message={authMessage}
        loading={authLoading}
        health={health}
        onModeChange={(mode) => {
          setAuthMode(mode);
          setAuthMessage("");
        }}
        onUsernameChange={setAuthUsername}
        onPasswordChange={setAuthPassword}
        onSubmit={(event) => void submitAuth(event)}
      />
    );
  }

  return (
    <div className="min-h-screen bg-mist">
      <header className="border-b border-line bg-white">
        <div className="mx-auto flex max-w-[1500px] flex-col gap-3 px-5 py-4 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-md bg-accent text-white">
              <Sparkles size={21} />
            </div>
            <div>
              <h1 className="text-xl font-bold text-ink">AI 内容运营助手</h1>
              <p className="text-sm text-slate-500">{workflow?.message ?? "本地工作台"}</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-sm">
            <StatusPill
              icon={<Server size={15} />}
              label={health ? `${health.text_llm} / ${health.image_generation}` : "后端连接中"}
              tone={health ? "success" : "neutral"}
            />
            {workflow?.thread_id && (
              <StatusPill
                icon={<FileText size={15} />}
                label={shortThread(workflow.thread_id)}
                tone="neutral"
              />
            )}
            <StatusPill
              icon={<User size={15} />}
              label={currentUser.username}
              tone="neutral"
            />
            <button
              className="inline-flex h-9 items-center gap-2 rounded-md border border-line bg-white px-3 text-sm font-medium text-ink hover:bg-slate-50 disabled:opacity-60"
              onClick={() => setChangePasswordOpen((value) => !value)}
              disabled={Boolean(loading)}
            >
              <KeyRound size={15} />
              修改密码
            </button>
            <button
              className="inline-flex h-9 items-center gap-2 rounded-md border border-line bg-white px-3 text-sm font-medium text-ink hover:bg-slate-50 disabled:opacity-60"
              onClick={() => void logout()}
              disabled={Boolean(authLoading)}
            >
              {authLoading === "logout" ? <Loader2 className="animate-spin" size={15} /> : <LogOut size={15} />}
              退出
            </button>
            <button
              className="inline-flex h-9 items-center gap-2 rounded-md border border-line bg-white px-3 text-sm font-medium text-ink hover:bg-slate-50 disabled:opacity-60"
              onClick={() => {
                void refreshHealth();
                void loadThreadHistory();
                if (workflow?.thread_id && !hasUnsavedArticle) {
                  void loadWorkflow(workflow.thread_id);
                }
              }}
              disabled={Boolean(loading)}
            >
              <RefreshCw size={15} />
              刷新
            </button>
            <button
              className="inline-flex h-9 items-center gap-2 rounded-md bg-ink px-3 text-sm font-medium text-white hover:bg-slate-700"
              onClick={resetWorkflow}
            >
              <RotateCcw size={15} />
              新建流程
            </button>
          </div>
        </div>
      </header>

      {changePasswordOpen && (
        <section className="border-b border-line bg-white">
          <form
            className="mx-auto flex max-w-[1500px] flex-col gap-3 px-5 py-4 md:flex-row md:items-end"
            onSubmit={(event) => void changePassword(event)}
          >
            <label className="flex-1 text-sm font-medium text-ink">
              当前密码
              <input
                className="mt-1 h-10 w-full rounded-md border border-line px-3 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-blue-100"
                type="password"
                value={currentPassword}
                onChange={(event) => setCurrentPassword(event.target.value)}
                autoComplete="current-password"
              />
            </label>
            <label className="flex-1 text-sm font-medium text-ink">
              新密码
              <input
                className="mt-1 h-10 w-full rounded-md border border-line px-3 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-blue-100"
                type="password"
                value={newPassword}
                onChange={(event) => setNewPassword(event.target.value)}
                autoComplete="new-password"
              />
            </label>
            <button
              className="inline-flex h-10 items-center justify-center gap-2 rounded-md bg-ink px-4 text-sm font-semibold text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-60"
              type="submit"
              disabled={authLoading === "change-password"}
            >
              {authLoading === "change-password" ? <Loader2 className="animate-spin" size={16} /> : <KeyRound size={16} />}
              确认修改
            </button>
            {authMessage && (
              <div className="rounded-md border border-orange-200 bg-orange-50 px-3 py-2 text-sm text-orange-800">
                {authMessage}
              </div>
            )}
          </form>
        </section>
      )}

      <main className="mx-auto grid max-w-[1500px] gap-5 px-5 py-5 lg:grid-cols-[390px_minmax(0,1fr)]">
        <aside className="space-y-4">
          <section className="rounded-lg border border-line bg-white p-4">
            <div className="mb-3 flex items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <History size={18} className="text-accent" />
                <h2 className="text-base font-semibold text-ink">历史记录</h2>
              </div>
              <button
                className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-line bg-white text-slate-600 hover:bg-slate-50 disabled:opacity-60"
                onClick={() => void loadThreadHistory()}
                disabled={historyLoading}
                title="刷新历史"
              >
                {historyLoading ? <Loader2 className="animate-spin" size={15} /> : <RefreshCw size={15} />}
              </button>
            </div>
            <div className="max-h-80 space-y-2 overflow-y-auto pr-1">
              {!historyLoading && threads.length === 0 && (
                <div className="rounded-md border border-dashed border-line bg-slate-50 p-3 text-sm text-slate-500">
                  暂无历史流程
                </div>
              )}
              {threads.map((thread) => {
                const isActive = workflow?.thread_id === thread.thread_id;
                return (
                  <button
                    key={thread.thread_id}
                    className={[
                      "w-full rounded-md border p-3 text-left transition",
                      isActive
                        ? "border-accent bg-blue-50"
                        : "border-line bg-white hover:border-accent hover:bg-slate-50"
                    ].join(" ")}
                    onClick={() => void loadWorkflow(thread.thread_id)}
                    disabled={Boolean(loading)}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span className="line-clamp-2 text-sm font-semibold text-ink">{thread.title}</span>
                      <StageBadge stage={thread.stage} />
                    </div>
                    <div className="mt-2 flex items-center gap-2 text-xs text-slate-500">
                      <Clock3 size={13} />
                      <span>{formatDateTime(thread.updated_at)}</span>
                    </div>
                    <div className="mt-2 flex flex-wrap gap-2 text-xs text-slate-500">
                      <span>{shortThread(thread.thread_id)}</span>
                      <span>{thread.checkpoint_count} checkpoints</span>
                      {thread.image_count > 0 && <span>{thread.image_count} 张图</span>}
                    </div>
                  </button>
                );
              })}
            </div>
          </section>

          <section className="rounded-lg border border-line bg-white p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-base font-semibold text-ink">内容方向</h2>
              {loading === "start" && <Loader2 className="animate-spin text-accent" size={18} />}
            </div>
            <textarea
              className="min-h-28 w-full resize-y rounded-md border border-line bg-white p-3 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-blue-100"
              value={topicDirection}
              onChange={(event) => setTopicDirection(event.target.value)}
              disabled={Boolean(loading)}
            />
            <button
              className="mt-3 inline-flex h-10 w-full items-center justify-center gap-2 rounded-md bg-accent px-4 text-sm font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-60"
              onClick={() => void startWorkflow()}
              disabled={Boolean(loading)}
            >
              {loading === "start" ? <Loader2 className="animate-spin" size={17} /> : <Play size={17} />}
              生成选题
            </button>
          </section>

          <section className="rounded-lg border border-line bg-white p-4">
            <h2 className="mb-4 text-base font-semibold text-ink">流程</h2>
            <div className="space-y-3">
              {stages.map((stage, index) => (
                <div key={stage.key} className="flex items-center gap-3">
                  <div
                    className={[
                      "flex h-7 w-7 shrink-0 items-center justify-center rounded-full border text-xs font-semibold",
                      index < currentStageIndex || workflow?.stage === "completed"
                        ? "border-success bg-success text-white"
                        : index === currentStageIndex
                          ? "border-accent bg-blue-50 text-accent"
                          : "border-line bg-white text-slate-400"
                    ].join(" ")}
                  >
                    {index < currentStageIndex || workflow?.stage === "completed" ? (
                      <Check size={14} />
                    ) : (
                      index + 1
                    )}
                  </div>
                  <span className="text-sm font-medium text-ink">{stage.label}</span>
                  {index === currentStageIndex && loading && (
                    <Loader2 className="ml-auto animate-spin text-accent" size={16} />
                  )}
                </div>
              ))}
            </div>
          </section>

          {error && (
            <div className="flex gap-2 rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700">
              <AlertCircle className="mt-0.5 shrink-0" size={17} />
              <span>{error}</span>
            </div>
          )}

          {workflow?.stage === "topic_selection" && (
            <section className="rounded-lg border border-line bg-white p-4">
              <h2 className="mb-3 text-base font-semibold text-ink">候选选题</h2>
              <div className="space-y-2">
                {workflow.data.topics.map((topic) => (
                  <button
                    key={topic}
                    className="group flex w-full items-start justify-between gap-3 rounded-md border border-line bg-white p-3 text-left text-sm hover:border-accent hover:bg-blue-50 disabled:opacity-60"
                    onClick={() => void selectTopic(topic)}
                    disabled={Boolean(loading)}
                  >
                    <span className="font-medium text-ink">{topic}</span>
                    {loading === "select_topic" ? (
                      <Loader2 className="mt-0.5 shrink-0 animate-spin text-accent" size={16} />
                    ) : (
                      <ChevronRight className="mt-0.5 shrink-0 text-slate-400 group-hover:text-accent" size={16} />
                    )}
                  </button>
                ))}
              </div>
            </section>
          )}

          {workflow?.stage === "draft_review" && (
            <section className="rounded-lg border border-line bg-white p-4">
              <h2 className="mb-3 text-base font-semibold text-ink">审稿</h2>
              <div className="grid grid-cols-2 gap-2">
                <button
                  className="inline-flex h-10 items-center justify-center gap-2 rounded-md border border-line bg-white px-3 text-sm font-semibold text-ink hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
                  onClick={() => void saveArticle()}
                  disabled={!hasUnsavedArticle || Boolean(loading)}
                >
                  {loading === "save_article" ? <Loader2 className="animate-spin" size={16} /> : <Save size={16} />}
                  保存修改
                </button>
                <button
                  className="inline-flex h-10 items-center justify-center gap-2 rounded-md bg-success px-3 text-sm font-semibold text-white hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-60"
                  onClick={() => void approveArticle()}
                  disabled={!canApprove}
                >
                  {loading === "approve" ? <Loader2 className="animate-spin" size={16} /> : <Check size={16} />}
                  通过
                </button>
              </div>
              {hasUnsavedArticle && (
                <p className="mt-2 text-xs text-warning">文章有未保存修改，保存后可通过审稿。</p>
              )}
              <textarea
                className="mt-4 min-h-24 w-full resize-y rounded-md border border-line bg-white p-3 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-blue-100"
                value={reviewFeedback}
                onChange={(event) => setReviewFeedback(event.target.value)}
              />
              <button
                className="mt-2 inline-flex h-10 w-full items-center justify-center gap-2 rounded-md border border-orange-200 bg-orange-50 px-3 text-sm font-semibold text-orange-800 hover:bg-orange-100 disabled:cursor-not-allowed disabled:opacity-60"
                onClick={() => void rejectArticle()}
                disabled={Boolean(loading)}
              >
                {loading === "reject" ? <Loader2 className="animate-spin" size={16} /> : <X size={16} />}
                驳回重写
              </button>
            </section>
          )}
        </aside>

        <section className="min-w-0 rounded-lg border border-line bg-white">
          <div className="flex flex-col gap-3 border-b border-line px-4 py-3 md:flex-row md:items-center md:justify-between">
            <div>
              <h2 className="text-base font-semibold text-ink">
                {workflow?.data.selected_topic || "内容预览"}
              </h2>
              <p className="text-sm text-slate-500">
                {workflow ? `${workflow.stage} · ${workflow.status}` : "等待启动"}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                className={[
                  "inline-flex h-9 items-center gap-2 rounded-md px-3 text-sm font-medium",
                  activeArticleTab === "edit"
                    ? "bg-ink text-white"
                    : "border border-line bg-white text-ink hover:bg-slate-50"
                ].join(" ")}
                onClick={() => setActiveArticleTab("edit")}
                disabled={!workflow?.data.article.content}
              >
                <FileText size={15} />
                编辑
              </button>
              <button
                className={[
                  "inline-flex h-9 items-center gap-2 rounded-md px-3 text-sm font-medium",
                  activeArticleTab === "preview"
                    ? "bg-ink text-white"
                    : "border border-line bg-white text-ink hover:bg-slate-50"
                ].join(" ")}
                onClick={() => setActiveArticleTab("preview")}
                disabled={!workflow?.data.article.content}
              >
                <Circle size={15} />
                预览
              </button>
              <button
                className="inline-flex h-9 items-center gap-2 rounded-md border border-line bg-white px-3 text-sm font-medium text-ink hover:bg-slate-50 disabled:opacity-60"
                onClick={() => void copyArticle()}
                disabled={!articleDraft}
              >
                <Clipboard size={15} />
                复制
              </button>
              {workflow?.data.article.content && !workflow.data.assets?.article_url && (
                <button
                  className="inline-flex h-9 items-center gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-3 text-sm font-medium text-emerald-800 hover:bg-emerald-100 disabled:opacity-60"
                  onClick={() => void persistAssets()}
                  disabled={Boolean(loading)}
                >
                  {loading === "persist_assets" ? <Loader2 className="animate-spin" size={15} /> : <Save size={15} />}
                  保存到本地
                </button>
              )}
            </div>
          </div>

          <div className="min-h-[680px] p-4">
            {!workflow && <EmptyState />}

            {workflow?.data.assets?.article_url && (
              <div className="mb-4 flex flex-wrap items-center gap-2 rounded-md border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">
                <span className="font-semibold">本地保存</span>
                <a
                  className="rounded-md border border-emerald-200 bg-white px-2 py-1 hover:bg-emerald-100"
                  href={workflow.data.assets.article_url}
                  target="_blank"
                  rel="noreferrer"
                >
                  文章 Markdown
                </a>
                {workflow.data.assets.visual_prompts_url && (
                  <a
                    className="rounded-md border border-emerald-200 bg-white px-2 py-1 hover:bg-emerald-100"
                    href={workflow.data.assets.visual_prompts_url}
                    target="_blank"
                    rel="noreferrer"
                  >
                    配图文案 JSON
                  </a>
                )}
                {workflow.data.assets.manifest_url && (
                  <a
                    className="rounded-md border border-emerald-200 bg-white px-2 py-1 hover:bg-emerald-100"
                    href={workflow.data.assets.manifest_url}
                    target="_blank"
                    rel="noreferrer"
                  >
                    资产清单
                  </a>
                )}
              </div>
            )}

            {workflow && activeArticleTab === "edit" && workflow.data.article.content && (
              <textarea
                className="h-[640px] w-full resize-y rounded-md border border-line bg-white p-4 font-mono text-sm leading-7 outline-none focus:border-accent focus:ring-2 focus:ring-blue-100"
                value={articleDraft}
                onChange={(event) => setArticleDraft(event.target.value)}
              />
            )}

            {workflow && activeArticleTab === "preview" && workflow.data.article.content && (
              <div className="markdown-body max-w-none rounded-md border border-line bg-white p-5">
                <ReactMarkdown>{articleDraft}</ReactMarkdown>
              </div>
            )}

            {workflow?.stage === "completed" && (
              <div className="mt-5 border-t border-line pt-5">
                <div className="mb-3 flex items-center gap-2">
                  <Image size={18} className="text-accent" />
                  <h3 className="text-base font-semibold text-ink">配图</h3>
                </div>
                <div className="grid gap-4 xl:grid-cols-3">
                  {workflow.data.visuals.map((visual) => (
                    <figure key={visual.index} className="overflow-hidden rounded-lg border border-line bg-white">
                      {visual.image_url ? (
                        <img
                          src={visual.image_url}
                          alt={visual.prompt}
                          className="aspect-square w-full object-cover"
                        />
                      ) : (
                        <div className="flex aspect-square items-center justify-center bg-slate-100 text-sm text-slate-500">
                          生成中
                        </div>
                      )}
                      <figcaption className="p-3 text-sm text-slate-600">{visual.prompt}</figcaption>
                    </figure>
                  ))}
                </div>
              </div>
            )}

            {workflow?.stage === "image_generation" && (
              <div className="mt-5 flex items-center gap-3 rounded-md border border-blue-200 bg-blue-50 p-4 text-sm text-blue-800">
                <Loader2 className="animate-spin" size={18} />
                <span>正在生成配图</span>
              </div>
            )}

            {workflow && (
              <details className="mt-5 rounded-md border border-line bg-slate-50 p-3" open={showDebug}>
                <summary
                  className="cursor-pointer text-sm font-semibold text-ink"
                  onClick={(event) => {
                    event.preventDefault();
                    setShowDebug((value) => !value);
                  }}
                >
                  原始响应
                </summary>
                {showDebug && (
                  <pre className="mt-3 max-h-96 overflow-auto rounded-md bg-ink p-4 text-xs text-slate-100">
                    {JSON.stringify(workflow, null, 2)}
                  </pre>
                )}
              </details>
            )}
          </div>
        </section>
      </main>
    </div>
  );
}

function AuthScreen({
  mode,
  username,
  password,
  message,
  loading,
  health,
  onModeChange,
  onUsernameChange,
  onPasswordChange,
  onSubmit
}: {
  mode: AuthMode;
  username: string;
  password: string;
  message: string;
  loading: string | null;
  health: HealthResponse | null;
  onModeChange: (mode: AuthMode) => void;
  onUsernameChange: (value: string) => void;
  onPasswordChange: (value: string) => void;
  onSubmit: (event: React.FormEvent<HTMLFormElement>) => void;
}) {
  const isRegister = mode === "register";

  return (
    <div className="min-h-screen bg-mist">
      <header className="border-b border-line bg-white">
        <div className="mx-auto flex max-w-[960px] items-center justify-between px-5 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-md bg-accent text-white">
              <Sparkles size={21} />
            </div>
            <div>
              <h1 className="text-xl font-bold text-ink">AI 内容运营助手</h1>
              <p className="text-sm text-slate-500">本地工作台</p>
            </div>
          </div>
          <StatusPill
            icon={<Server size={15} />}
            label={health ? `${health.text_llm} / ${health.image_generation}` : "后端连接中"}
            tone={health ? "success" : "neutral"}
          />
        </div>
      </header>

      <main className="mx-auto flex min-h-[calc(100vh-73px)] max-w-[960px] items-center px-5 py-8">
        <section className="grid w-full gap-5 lg:grid-cols-[1fr_380px] lg:items-center">
          <div className="space-y-4">
            <div className="inline-flex h-10 items-center gap-2 rounded-md border border-line bg-white px-3 text-sm font-medium text-slate-600">
              <Lock size={16} className="text-accent" />
              账号登录后访问工作流历史和本地资产
            </div>
            <div>
              <h2 className="text-3xl font-bold leading-tight text-ink">继续你的内容生产流程</h2>
              <p className="mt-3 max-w-xl text-base leading-7 text-slate-600">
                登录后可以恢复上次的 thread、继续审稿、查看已保存文章和配图。
              </p>
            </div>
          </div>

          <form className="rounded-lg border border-line bg-white p-5" onSubmit={onSubmit}>
            <div className="mb-4 grid grid-cols-2 gap-2 rounded-md bg-slate-100 p-1">
              <button
                className={[
                  "h-9 rounded-md text-sm font-semibold",
                  mode === "login" ? "bg-white text-ink shadow-sm" : "text-slate-500 hover:text-ink"
                ].join(" ")}
                type="button"
                onClick={() => onModeChange("login")}
              >
                登录
              </button>
              <button
                className={[
                  "h-9 rounded-md text-sm font-semibold",
                  mode === "register" ? "bg-white text-ink shadow-sm" : "text-slate-500 hover:text-ink"
                ].join(" ")}
                type="button"
                onClick={() => onModeChange("register")}
              >
                注册
              </button>
            </div>

            <label className="block text-sm font-medium text-ink">
              用户名
              <div className="mt-1 flex h-10 items-center gap-2 rounded-md border border-line px-3 focus-within:border-accent focus-within:ring-2 focus-within:ring-blue-100">
                <User size={16} className="text-slate-400" />
                <input
                  className="h-full min-w-0 flex-1 bg-transparent text-sm outline-none"
                  value={username}
                  onChange={(event) => onUsernameChange(event.target.value)}
                  autoComplete="username"
                />
              </div>
            </label>

            <label className="mt-3 block text-sm font-medium text-ink">
              密码
              <div className="mt-1 flex h-10 items-center gap-2 rounded-md border border-line px-3 focus-within:border-accent focus-within:ring-2 focus-within:ring-blue-100">
                <Lock size={16} className="text-slate-400" />
                <input
                  className="h-full min-w-0 flex-1 bg-transparent text-sm outline-none"
                  type="password"
                  value={password}
                  onChange={(event) => onPasswordChange(event.target.value)}
                  autoComplete={isRegister ? "new-password" : "current-password"}
                />
              </div>
            </label>

            {message && (
              <div className="mt-4 flex gap-2 rounded-md border border-orange-200 bg-orange-50 p-3 text-sm text-orange-800">
                <AlertCircle className="mt-0.5 shrink-0" size={16} />
                <span>{message}</span>
              </div>
            )}

            <button
              className="mt-4 inline-flex h-10 w-full items-center justify-center gap-2 rounded-md bg-accent px-4 text-sm font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-60"
              type="submit"
              disabled={Boolean(loading)}
            >
              {loading === mode ? <Loader2 className="animate-spin" size={17} /> : <KeyRound size={17} />}
              {isRegister ? "创建账号" : "登录工作台"}
            </button>
          </form>
        </section>
      </main>
    </div>
  );
}

function EmptyState() {
  return (
    <div className="flex min-h-[620px] items-center justify-center rounded-md border border-dashed border-line bg-slate-50">
      <div className="text-center">
        <Sparkles className="mx-auto mb-3 text-accent" size={30} />
        <p className="text-sm font-medium text-ink">等待生成内容</p>
      </div>
    </div>
  );
}

function StatusPill({
  icon,
  label,
  tone
}: {
  icon: React.ReactNode;
  label: string;
  tone: "success" | "neutral";
}) {
  return (
    <span
      className={[
        "inline-flex h-9 items-center gap-2 rounded-md border px-3 text-sm",
        tone === "success"
          ? "border-emerald-200 bg-emerald-50 text-emerald-800"
          : "border-line bg-slate-50 text-slate-600"
      ].join(" ")}
    >
      {icon}
      {label}
    </span>
  );
}

function StageBadge({ stage }: { stage: Stage }) {
  const tone =
    stage === "completed"
      ? "border-emerald-200 bg-emerald-50 text-emerald-800"
      : stage === "draft_review"
        ? "border-orange-200 bg-orange-50 text-orange-800"
        : stage === "image_generation"
          ? "border-blue-200 bg-blue-50 text-blue-800"
          : "border-slate-200 bg-slate-50 text-slate-600";

  return (
    <span className={`shrink-0 rounded-md border px-2 py-0.5 text-xs font-medium ${tone}`}>
      {stageLabels[stage]}
    </span>
  );
}

async function resumeWorkflow(
  threadId: string,
  payload: {
    action: AvailableAction["action"];
    data: Record<string, unknown>;
  }
) {
  return requestJson<WorkflowResponse>(`/api/v1/workflow/resume/${threadId}`, {
    method: "POST",
    body: JSON.stringify(payload)
  });
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {})
    }
  });
  const text = await response.text();
  const payload = text ? JSON.parse(text) : null;
  if (!response.ok) {
    const detail = payload?.detail;
    throw new ApiError(response.status, formatApiDetail(detail));
  }
  return payload as T;
}

class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function formatApiDetail(detail: unknown) {
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object") {
    const value = detail as { message?: unknown; retry_after_seconds?: unknown };
    if (typeof value.message === "string") {
      if (typeof value.retry_after_seconds === "number") {
        return `${value.message}，剩余 ${value.retry_after_seconds} 秒`;
      }
      return value.message;
    }
  }
  return "请求失败";
}

function isAuthError(error: unknown) {
  return error instanceof ApiError && (error.status === 401 || error.status === 403);
}

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

function shortThread(threadId: string) {
  return `${threadId.slice(0, 8)}...${threadId.slice(-4)}`;
}

function formatDateTime(value: string | null) {
  if (!value) return "未知时间";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit"
  }).format(date);
}

export default App;
