import { Loader2, Send } from 'lucide-react';
import { useState } from 'react';

interface TaskInputProps {
  onSubmit: (description: string) => void;
  isLoading: boolean;
}

const MAX_LENGTH = 5000;

export function TaskInput({ onSubmit, isLoading }: TaskInputProps) {
  const [description, setDescription] = useState('');

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = description.trim();
    if (!trimmed || isLoading) return;
    onSubmit(trimmed);
    setDescription('');
  };

  const remaining = MAX_LENGTH - description.length;
  const isEmpty = description.trim().length === 0;

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-3">
      <div className="relative">
        <textarea
          value={description}
          onChange={(e) => setDescription(e.target.value.slice(0, MAX_LENGTH))}
          placeholder="Describe your task… e.g., 'Write a one-page summary of quantum computing with key points and future applications.'"
          disabled={isLoading}
          rows={5}
          className="w-full resize-none rounded-xl border border-gray-700/60 bg-gray-900/80 px-4 py-3.5 pr-4 pb-8 text-sm text-gray-100 placeholder-gray-500 shadow-inner transition-colors focus:border-violet-500/60 focus:outline-none focus:ring-2 focus:ring-violet-500/20 disabled:cursor-not-allowed disabled:opacity-50"
        />
        {/* Character counter */}
        <span
          className={`absolute bottom-3 right-3 text-xs tabular-nums transition-colors ${
            remaining < 200 ? 'text-amber-400' : 'text-gray-500'
          }`}
        >
          {description.length}/{MAX_LENGTH}
        </span>
      </div>

      <button
        type="submit"
        disabled={isEmpty || isLoading}
        className="flex items-center justify-center gap-2 rounded-xl bg-violet-600 px-6 py-3 text-sm font-semibold text-white shadow-lg shadow-violet-500/25 transition-all hover:bg-violet-500 hover:shadow-violet-500/40 active:scale-95 disabled:cursor-not-allowed disabled:opacity-50 disabled:shadow-none"
      >
        {isLoading ? (
          <>
            <Loader2 className="h-4 w-4 animate-spin" />
            <span>Processing…</span>
          </>
        ) : (
          <>
            <Send className="h-4 w-4" />
            <span>Run Task</span>
          </>
        )}
      </button>
    </form>
  );
}
