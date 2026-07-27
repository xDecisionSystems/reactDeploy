import {
  Activity,
  ArrowUpRight,
  Box,
  Check,
  ChevronRight,
  CircleAlert,
  Clock3,
  Code2,
  Copy,
  Database,
  FileArchive,
  GitBranch,
  Globe2,
  LoaderCircle,
  LogOut,
  MoreHorizontal,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Search,
  Server,
  ShieldCheck,
  Trash2,
  UploadCloud,
  X,
} from "lucide-react";
import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api";
import type { Job, Project, Session } from "./types";

const statusLabel: Record<Project["status"], string> = {
  queued: "Queued",
  building: "Building",
  active: "Live",
  failed: "Failed",
  stopped: "Paused",
};

function bytes(value: number) {
  if (!value) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const index = Math.min(Math.floor(Math.log(value) / Math.log(1024)), units.length - 1);
  return `${(value / 1024 ** index).toFixed(index ? 1 : 0)} ${units[index]}`;
}

function ago(value: string) {
  const seconds = Math.floor((Date.now() - new Date(value).getTime()) / 1000);
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
}

function Login({ onLogin }: { onLogin: (session: Session) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      onLogin(await api.login(username, password));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to sign in");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login-shell">
      <section className="login-panel">
        <div className="brand brand-large">
          <span className="brand-mark"><Code2 size={22} /></span>
          <span>ReactDeploy</span>
        </div>
        <div className="login-copy">
          <p className="eyebrow">Private deployment console</p>
          <h1>Build in private.<br />Preview in public.</h1>
          <p>One secure control room for every React preview running through your tunnel.</p>
        </div>
        <div className="login-signal">
          <span className="pulse-dot" />
          Cloudflare tunnel ready
        </div>
      </section>
      <section className="login-form-wrap">
        <form className="login-form" onSubmit={submit}>
          <div className="mobile-brand brand">
            <span className="brand-mark"><Code2 size={20} /></span>
            <span>ReactDeploy</span>
          </div>
          <ShieldCheck className="login-icon" size={30} />
          <h2>Welcome back</h2>
          <p>Sign in with your administrator account.</p>
          <label>
            Username
            <input autoFocus autoComplete="username" value={username}
              onChange={(event) => setUsername(event.target.value)} required />
          </label>
          <label>
            Password
            <input type="password" autoComplete="current-password" value={password}
              onChange={(event) => setPassword(event.target.value)} required />
          </label>
          {error && <div className="form-error"><CircleAlert size={16} />{error}</div>}
          <button className="button primary wide" disabled={busy}>
            {busy ? <LoaderCircle className="spin" size={18} /> : <ShieldCheck size={18} />}
            {busy ? "Signing in…" : "Sign in securely"}
          </button>
        </form>
      </section>
    </main>
  );
}

type CreateDialogProps = {
  onClose: () => void;
  onCreated: (project: Project) => void;
};

function CreateDialog({ onClose, onCreated }: CreateDialogProps) {
  const [source, setSource] = useState<"upload-source" | "upload-prebuilt" | "git">("upload-source");
  const [name, setName] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [repoUrl, setRepoUrl] = useState("");
  const [repoBranch, setRepoBranch] = useState("main");
  const [repoToken, setRepoToken] = useState("");
  const [webhook, setWebhook] = useState(false);
  const [outputDir, setOutputDir] = useState("dist");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const archiveInput = useRef<HTMLInputElement>(null);

  const slug = name.toLowerCase().trim().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const form = new FormData();
    form.set("name", name);
    form.set("source_type", source);
    form.set("output_dir", outputDir);
    if (source === "git") {
      form.set("repo_url", repoUrl);
      form.set("repo_branch", repoBranch || "main");
      form.set("repo_token", repoToken);
      form.set("webhook_enabled", String(webhook));
    } else {
      files.forEach((file) => {
        const path = (file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name;
        form.append("files", file, path);
      });
    }
    try {
      onCreated(await api.createProject(form));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to create project");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="dialog-backdrop" role="presentation">
      <section className="dialog create-dialog" role="dialog" aria-modal="true">
        <header className="dialog-header">
          <div>
            <p className="eyebrow">New preview</p>
            <h2>Add a React site</h2>
          </div>
          <button className="icon-button" onClick={onClose}><X size={20} /></button>
        </header>
        <form onSubmit={submit}>
          <div className="source-tabs">
            <button type="button" className={source === "upload-source" ? "active" : ""}
              onClick={() => setSource("upload-source")}><UploadCloud size={18} />Source</button>
            <button type="button" className={source === "upload-prebuilt" ? "active" : ""}
              onClick={() => setSource("upload-prebuilt")}><FileArchive size={18} />Prebuilt</button>
            <button type="button" className={source === "git" ? "active" : ""}
              onClick={() => setSource("git")}><GitBranch size={18} />Git repo</button>
          </div>
          <div className="form-grid">
            <label className="span-2">
              Project name
              <input value={name} onChange={(event) => setName(event.target.value)}
                placeholder="Design system sandbox" required />
              <small>Preview URL: /{slug || "project-name"}/</small>
            </label>
            {source === "git" ? (
              <>
                <label className="span-2">
                  Repository URL
                  <input type="url" value={repoUrl} onChange={(event) => setRepoUrl(event.target.value)}
                    placeholder="https://github.com/org/project.git" required />
                </label>
                <label>
                  Branch
                  <input value={repoBranch} onChange={(event) => setRepoBranch(event.target.value)}
                    placeholder="main" required />
                </label>
                <label>
                  Read-only token <span className="optional">optional</span>
                  <input type="password" value={repoToken}
                    onChange={(event) => setRepoToken(event.target.value)}
                    placeholder="Private repositories only" />
                </label>
                <label className="switch-row span-2">
                  <span>
                    <strong>Automatic webhook rebuilds</strong>
                    <small>Off by default. Manual updates remain available.</small>
                  </span>
                  <input type="checkbox" checked={webhook}
                    onChange={(event) => setWebhook(event.target.checked)} />
                </label>
              </>
            ) : (
              <div className="upload-zone span-2">
                <UploadCloud size={28} />
                <strong>{files.length ? `${files.length} file${files.length === 1 ? "" : "s"} selected` : "Choose a folder or ZIP archive"}</strong>
                <span>{source === "upload-prebuilt" ? "Include index.html and static assets" : "Include package.json and a lock file"}</span>
                <div className="upload-choices">
                  <button type="button" className="button secondary" onClick={() => fileInput.current?.click()}>
                    Choose folder
                  </button>
                  <button type="button" className="button secondary" onClick={() => archiveInput.current?.click()}>
                    Choose ZIP
                  </button>
                </div>
                <input ref={fileInput} type="file" multiple hidden
                  {...({ webkitdirectory: "", directory: "" } as object)}
                  onChange={(event) => setFiles(Array.from(event.target.files || []))} />
                <input ref={archiveInput} type="file" accept=".zip,application/zip" hidden
                  onChange={(event) => setFiles(Array.from(event.target.files || []))} />
              </div>
            )}
            {source !== "upload-prebuilt" && (
              <label>
                Output directory
                <input value={outputDir} onChange={(event) => setOutputDir(event.target.value)}
                  placeholder="dist" required />
              </label>
            )}
          </div>
          {error && <div className="form-error"><CircleAlert size={16} />{error}</div>}
          <footer className="dialog-footer">
            <button type="button" className="button ghost" onClick={onClose}>Cancel</button>
            <button className="button primary" disabled={busy || !name || (source !== "git" && !files.length)}>
              {busy ? <LoaderCircle className="spin" size={18} /> : <Plus size={18} />}
              {busy ? "Creating…" : "Create preview"}
            </button>
          </footer>
        </form>
      </section>
    </div>
  );
}

type DetailProps = {
  project: Project;
  isAdmin: boolean;
  onClose: () => void;
  onChanged: () => void;
};

function ProjectDetail({ project, isAdmin, onClose, onChanged }: DetailProps) {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [selectedJob, setSelectedJob] = useState<Job | null>(null);
  const [logs, setLogs] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [confirmName, setConfirmName] = useState("");
  const [showDelete, setShowDelete] = useState(false);
  const [editingQuota, setEditingQuota] = useState(false);
  const [quotaInput, setQuotaInput] = useState(() => String(Math.round(project.quota_bytes / (1024 * 1024))));
  const updateInput = useRef<HTMLInputElement>(null);

  const loadJobs = useCallback(async () => {
    try {
      const values = await api.jobs(project.id);
      setJobs(values);
      if (!selectedJob && values.length) setSelectedJob(values[0]);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to load builds");
    }
  }, [project.id, selectedJob]);

  useEffect(() => {
    void loadJobs();
    const timer = window.setInterval(loadJobs, 3000);
    return () => window.clearInterval(timer);
  }, [loadJobs]);

  useEffect(() => {
    if (!selectedJob) return;
    void api.logs(selectedJob.id).then(setLogs).catch(() => setLogs("Unable to load logs."));
  }, [selectedJob, jobs]);

  async function act(label: string, operation: () => Promise<unknown>) {
    setBusy(label);
    setError("");
    try {
      await operation();
      await loadJobs();
      onChanged();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Action failed");
    } finally {
      setBusy("");
    }
  }

  async function uploadUpdate(fileList: FileList | null) {
    if (!fileList?.length) return;
    const form = new FormData();
    form.set("source_type", project.source_type === "upload-prebuilt" ? "upload-prebuilt" : "upload-source");
    Array.from(fileList).forEach((file) => {
      const path = (file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name;
      form.append("files", file, path);
    });
    await act("update", () => api.updateUpload(project.id, form));
  }

  async function saveQuota() {
    const megabytes = Number(quotaInput);
    if (!Number.isFinite(megabytes) || megabytes <= 0) {
      setError("Quota must be a positive number of megabytes");
      return;
    }
    await act("quota", () => api.patchProject(project.id, { quota_bytes: Math.round(megabytes * 1024 * 1024) }));
    setEditingQuota(false);
  }

  return (
    <div className="dialog-backdrop detail-backdrop">
      <section className="detail-panel" role="dialog" aria-modal="true">
        <header className="detail-header">
          <div className="project-identity">
            <span className="project-icon"><Box size={21} /></span>
            <div><h2>{project.name}</h2><span>/{project.slug}/</span></div>
          </div>
          <button className="icon-button" onClick={onClose}><X size={20} /></button>
        </header>
        <div className="detail-actions">
          <a className="button primary" href={project.public_url} target="_blank" rel="noreferrer">
            Open preview <ArrowUpRight size={17} />
          </a>
          {project.source_type === "git" ? (
            <button className="button secondary" disabled={!!busy}
              onClick={() => void act("update", () => api.updateGit(project.id))}>
              <RefreshCw className={busy === "update" ? "spin" : ""} size={17} />Update from Git
            </button>
          ) : (
            <>
              <button className="button secondary" disabled={!!busy}
                onClick={() => updateInput.current?.click()}>
                <UploadCloud size={17} />Upload update
              </button>
              <input ref={updateInput} hidden type="file" multiple
                {...({ webkitdirectory: "", directory: "" } as object)}
                onChange={(event) => void uploadUpdate(event.target.files)} />
            </>
          )}
          {project.status === "stopped" ? (
            <button className="button secondary" disabled={!!busy}
              onClick={() => void act("start", () => api.start(project.id))}><Play size={17} />Start</button>
          ) : (
            <button className="button secondary" disabled={!!busy}
              onClick={() => void act("stop", () => api.stop(project.id))}><Pause size={17} />Pause</button>
          )}
          <button className="icon-button danger" onClick={() => setShowDelete(true)}><Trash2 size={18} /></button>
        </div>
        {error && <div className="form-error detail-error"><CircleAlert size={16} />{error}</div>}
        <div className="detail-stats">
          <div><span>Status</span><strong className={`status-text ${project.status}`}>{statusLabel[project.status]}</strong></div>
          <div><span>Source</span><strong>{project.source_type === "git" ? "Git repository" : project.source_type === "upload-prebuilt" ? "Prebuilt" : "Source upload"}</strong></div>
          <div><span>Artifact</span><strong>{bytes(project.current_artifact_bytes)}</strong></div>
          <div>
            <span>Quota</span>
            {editingQuota ? (
              <div className="quota-edit">
                <input
                  type="number"
                  min="1"
                  step="1"
                  value={quotaInput}
                  onChange={(event) => setQuotaInput(event.target.value)}
                  disabled={busy === "quota"}
                />
                <span className="muted">MB</span>
                <button className="icon-button" title="Save quota" disabled={busy === "quota"}
                  onClick={() => void saveQuota()}><Check size={16} /></button>
                <button className="icon-button" title="Cancel"
                  onClick={() => {
                    setEditingQuota(false);
                    setQuotaInput(String(Math.round(project.quota_bytes / (1024 * 1024))));
                  }}><X size={16} /></button>
              </div>
            ) : (
              <strong>
                {bytes(project.quota_bytes)}
                {isAdmin && (
                  <button className="icon-button quota-edit-trigger" title="Edit quota"
                    onClick={() => setEditingQuota(true)}>
                    <MoreHorizontal size={14} />
                  </button>
                )}
              </strong>
            )}
          </div>
        </div>
        {project.source_type === "git" && (
          <>
            <section className="repo-card">
              <GitBranch size={20} />
              <div><strong>{project.repo_url}</strong><span>{project.repo_branch} · {project.last_commit?.slice(0, 8) || "No deployed commit"}</span></div>
              <span className={`mini-pill ${project.webhook_enabled ? "on" : ""}`}>{project.webhook_enabled ? "Auto" : "Manual"}</span>
            </section>
            {project.webhook_secret && (
              <section className="webhook-secret">
                <div><strong>Save the webhook secret now</strong><span>It will not be shown again.</span></div>
                <code>{project.webhook_secret}</code>
                <button className="icon-button" title="Copy secret"
                  onClick={() => void navigator.clipboard.writeText(project.webhook_secret || "")}>
                  <Copy size={17} />
                </button>
              </section>
            )}
          </>
        )}
        <section className="build-section">
          <div className="section-heading">
            <div><p className="eyebrow">Build activity</p><h3>Recent jobs</h3></div>
            <button className="icon-button" onClick={() => void loadJobs()}><RefreshCw size={17} /></button>
          </div>
          <div className="build-layout">
            <div className="job-list">
              {jobs.map((job) => (
                <button key={job.id} className={selectedJob?.id === job.id ? "selected" : ""}
                  onClick={() => setSelectedJob(job)}>
                  <span className={`job-indicator ${job.status}`}>
                    {job.status === "building" ? <LoaderCircle className="spin" size={15} /> :
                      job.status === "succeeded" ? <Check size={15} /> :
                        job.status === "failed" ? <X size={15} /> : <Clock3 size={15} />}
                  </span>
                  <span><strong>{job.trigger_type.replaceAll("-", " ")}</strong><small>{ago(job.queued_at)}</small></span>
                  <ChevronRight size={16} />
                </button>
              ))}
              {!jobs.length && <p className="empty-jobs">No builds yet.</p>}
            </div>
            <pre className="log-view">{logs || "Select a build to view its logs."}</pre>
          </div>
        </section>
        {showDelete && (
          <div className="delete-confirm">
            <div>
              <CircleAlert size={22} />
              <h3>Delete {project.name}?</h3>
              <p>This permanently removes its public preview, current artifact, source, and credentials.</p>
              <label>Type <strong>{project.name}</strong> to confirm
                <input autoFocus value={confirmName} onChange={(event) => setConfirmName(event.target.value)} />
              </label>
              <div>
                <button className="button ghost" onClick={() => setShowDelete(false)}>Cancel</button>
                <button className="button destructive" disabled={confirmName !== project.name || !!busy}
                  onClick={() => void act("delete", () => api.delete(project.id, confirmName).then(onClose))}>
                  <Trash2 size={17} />Delete permanently
                </button>
              </div>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}

function Dashboard({ session, onLogout }: { session: Session; onLogout: () => void }) {
  const [projects, setProjects] = useState<Project[]>([]);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [createOpen, setCreateOpen] = useState(false);
  const [selected, setSelected] = useState<Project | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      setProjects(await api.projects());
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to load projects");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = window.setInterval(load, 4000);
    return () => window.clearInterval(timer);
  }, [load]);

  const selectedId = selected?.id;
  useEffect(() => {
    if (!selectedId) return;
    const updated = projects.find((project) => project.id === selectedId);
    if (updated) {
      setSelected((current) => current?.webhook_secret
        ? { ...updated, webhook_secret: current.webhook_secret }
        : updated);
    }
  }, [projects, selectedId]);

  const visible = useMemo(
    () => projects.filter((project) => {
      const matches = project.name.toLowerCase().includes(query.toLowerCase()) ||
        project.slug.includes(query.toLowerCase());
      return matches && (filter === "all" || project.status === filter);
    }),
    [projects, query, filter],
  );
  const live = projects.filter((project) => project.status === "active").length;
  const building = projects.filter((project) => ["queued", "building"].includes(project.status)).length;
  const storage = projects.reduce((total, project) => total + project.current_artifact_bytes, 0);

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand"><span className="brand-mark"><Code2 size={20} /></span><span>ReactDeploy</span></div>
        <div className="topbar-status"><span className="pulse-dot" />Tunnel online</div>
        <div className="account">
          <span className="avatar">{session.user.username.slice(0, 2).toUpperCase()}</span>
          <div><strong>{session.user.username}</strong><span>{session.user.role}</span></div>
          <button className="icon-button" title="Sign out" onClick={onLogout}><LogOut size={17} /></button>
        </div>
      </header>
      <main className="content">
        <section className="page-header">
          <div><p className="eyebrow">Deployment overview</p><h1>Your React previews</h1>
            <p>Build, inspect, and share every test site from one place.</p></div>
          <button className="button primary new-project" onClick={() => setCreateOpen(true)}>
            <Plus size={18} />Add webpage
          </button>
        </section>
        <section className="metric-grid">
          <article><span className="metric-icon mint"><Globe2 size={20} /></span><div><span>Live previews</span><strong>{live}</strong><small>public through tunnel</small></div></article>
          <article><span className="metric-icon amber"><Activity size={20} /></span><div><span>In progress</span><strong>{building}</strong><small>queued or building</small></div></article>
          <article><span className="metric-icon blue"><Database size={20} /></span><div><span>Artifact storage</span><strong>{bytes(storage)}</strong><small>current versions only</small></div></article>
          <article><span className="metric-icon violet"><Server size={20} /></span><div><span>Total projects</span><strong>{projects.length}</strong><small>on this deployment</small></div></article>
        </section>
        <section className="project-section">
          <header className="section-heading">
            <div><p className="eyebrow">Sites</p><h2>All projects</h2></div>
            <div className="controls">
              <label className="search"><Search size={17} /><input placeholder="Search projects"
                value={query} onChange={(event) => setQuery(event.target.value)} /></label>
              <select value={filter} onChange={(event) => setFilter(event.target.value)}>
                <option value="all">All statuses</option><option value="active">Live</option>
                <option value="building">Building</option><option value="failed">Failed</option>
                <option value="stopped">Paused</option>
              </select>
            </div>
          </header>
          {error && <div className="form-error"><CircleAlert size={16} />{error}</div>}
          <div className="project-table">
            <div className="table-head"><span>Project</span><span>Status</span><span>Source</span><span>Last update</span><span>Storage</span><span /></div>
            {visible.map((project) => (
              <button className="project-row" key={project.id} onClick={() => setSelected(project)}>
                <span className="project-cell">
                  <span className="project-icon"><Box size={20} /></span>
                  <span><strong>{project.name}</strong><small>/{project.slug}/</small></span>
                </span>
                <span><span className={`status-pill ${project.status}`}>
                  {project.status === "building" && <LoaderCircle className="spin" size={13} />}
                  {statusLabel[project.status]}</span></span>
                <span className="source-cell">{project.source_type === "git" ? <GitBranch size={16} /> : <UploadCloud size={16} />}
                  {project.source_type === "git" ? project.repo_branch : project.source_type === "upload-prebuilt" ? "Prebuilt" : "Upload"}</span>
                <span className="muted">{ago(project.updated_at)}</span>
                <span className="muted">{bytes(project.current_artifact_bytes)}</span>
                <span><MoreHorizontal size={19} /></span>
              </button>
            ))}
            {!visible.length && !loading && (
              <div className="empty-state"><span><Box size={28} /></span><h3>No projects found</h3>
                <p>{projects.length ? "Try a different search or filter." : "Add your first React preview to get started."}</p>
                {!projects.length && <button className="button secondary" onClick={() => setCreateOpen(true)}><Plus size={17} />Add webpage</button>}
              </div>
            )}
            {loading && <div className="loading-state"><LoaderCircle className="spin" size={22} />Loading projects…</div>}
          </div>
        </section>
        <footer className="page-footer"><span><ShieldCheck size={15} />Management protected by secure login</span><span><Globe2 size={15} />Previews publicly available</span></footer>
      </main>
      {createOpen && <CreateDialog onClose={() => setCreateOpen(false)}
        onCreated={(project) => { setCreateOpen(false); setSelected(project); void load(); }} />}
      {selected && (
        <ProjectDetail
          project={selected}
          isAdmin={session.user.role === "administrator"}
          onClose={() => setSelected(null)}
          onChanged={load}
        />
      )}
    </div>
  );
}

export default function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [checking, setChecking] = useState(true);

  useEffect(() => {
    api.session().then(setSession).catch(() => setSession(null)).finally(() => setChecking(false));
  }, []);

  if (checking) return <div className="boot-screen"><span className="brand-mark"><Code2 size={23} /></span><LoaderCircle className="spin" size={20} /></div>;
  if (!session) return <Login onLogin={setSession} />;
  return <Dashboard session={session} onLogout={() => void api.logout().finally(() => setSession(null))} />;
}
