export type TaskStatusType = 'pending' | 'processing' | 'completed' | 'failed';

export interface Task {
  id: string;
  description: string;
  status: TaskStatusType;
  result: string | null;
  error: string | null;
  active_provider?: string | null;
  active_model?: string | null;
  failover_status?: string | null;
  failover_message?: string | null;
  created_at: string;
  updated_at: string | null;
}

export interface TaskCreate {
  description: string;
}

export interface TaskListResponse {
  tasks: Task[];
  total: number;
}
