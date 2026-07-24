export type User = {
  id: string;
  username: string;
  role: string;
};
export type Session = {
  user: User;
  csrf_token: string;
};

export type Project = {
  id: string;
  name: string;
  slug: string;
  status: "queued" | "building" | "active" | "failed" | "stopped";
  source_type: "upload-source" | "upload-prebuilt" | "git";
  repo_url?: string;
  repo_branch: string;
  webhook_enabled: boolean;
  output_dir: string;
  quota_bytes: number;
  current_artifact_bytes: number;
  current_job_id?: string;
  last_commit?: string;
  created_at: string;
  updated_at: string;
  public_url: string;
  webhook_secret?: string;
};

export type Job = {
  id: string;
  project_id: string;
  trigger_type: string;
  status: "queued" | "building" | "succeeded" | "failed" | "cancelled";
  source_commit?: string;
  error?: string;
  artifact_bytes: number;
  queued_at: string;
  started_at?: string;
  completed_at?: string;
};
