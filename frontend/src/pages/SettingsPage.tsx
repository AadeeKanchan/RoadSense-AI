import React, { useEffect, useState } from 'react';
import { Cpu, Database, Monitor, Moon, Sun, Trash2 } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import { apiRequest, ApiError } from '../services/api';
import { ConfirmModal } from '../components/ui/ConfirmModal';
import { AlertBanner, Button, Card, LoadingState } from '../components/ui/Primitives';
import type { AppSettingItem, ModelStatus } from '../types';

export function SettingsPage() {
  const { user } = useAuth();
  const { mode, setMode } = useTheme();

  const [settings, setSettings] = useState<AppSettingItem[]>([]);
  const [formValues, setFormValues] = useState<Record<string, string>>({});
  const [modelStatus, setModelStatus] = useState<ModelStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [sampleBusy, setSampleBusy] = useState(false);
  const [confirmClearOpen, setConfirmClearOpen] = useState(false);

  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const loadSettings = async () => {
    setLoading(true);
    try {
      const res = await apiRequest<{ settings: AppSettingItem[]; model_status: ModelStatus }>(
        '/settings'
      );
      setSettings(res.settings);
      setModelStatus(res.model_status);
      const map: Record<string, string> = {};
      for (const s of res.settings) map[s.key] = s.value;
      setFormValues(map);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load settings.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadSettings();
  }, []);

  const handleSaveSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      await apiRequest('/settings', {
        method: 'PUT',
        body: JSON.stringify({ settings: formValues }),
      });
      setSuccess('Matching thresholds and risk prioritization weights saved.');
      await loadSettings();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to update settings.');
    } finally {
      setSaving(false);
    }
  };

  const handleLoadSample = async () => {
    setSampleBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await apiRequest<{ message: string }>('/settings/sample-data', {
        method: 'POST',
      });
      setSuccess(res.message);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load sample dataset.');
    } finally {
      setSampleBusy(false);
    }
  };

  const handleClearSample = async () => {
    setSampleBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await apiRequest<{ message: string }>('/settings/sample-data', {
        method: 'DELETE',
      });
      setSuccess(res.message);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to remove sample dataset.');
    } finally {
      setSampleBusy(false);
      setConfirmClearOpen(false);
    }
  };

  if (loading) return <LoadingState label="Loading system configuration..." />;

  const isAdmin = user?.role === 'ADMIN';

  return (
    <div className="space-y-6 max-w-4xl">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-[var(--text-primary)]">
          Application Settings
        </h1>
        <p className="mt-0.5 text-xs text-[var(--text-secondary)]">
          Configure appearance, AI model inspection status, damage matching thresholds, and risk scoring weights.
        </p>
      </div>

      {error && <AlertBanner type="error" message={error} onDismiss={() => setError(null)} />}
      {success && <AlertBanner type="success" message={success} onDismiss={() => setSuccess(null)} />}

      {/* Appearance */}
      <Card className="p-5 space-y-3">
        <h2 className="text-sm font-semibold">Theme Preference</h2>
        <div className="grid grid-cols-3 gap-2.5 max-w-md">
          {[
            { id: 'dark', label: 'Dark (Obsidian)', icon: Moon },
            { id: 'light', label: 'Light (Zinc)', icon: Sun },
            { id: 'system', label: 'System', icon: Monitor },
          ].map((opt) => {
            const Icon = opt.icon;
            const active = mode === opt.id;
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => setMode(opt.id as 'dark' | 'light' | 'system')}
                className={`flex items-center justify-center gap-2 rounded-xl border px-3 py-2.5 text-xs font-medium cursor-pointer transition-colors ${
                  active
                    ? 'border-[var(--text-primary)] bg-[var(--bg-elevated)] text-[var(--text-primary)]'
                    : 'border-[var(--border-subtle)] bg-[var(--bg-secondary)] text-[var(--text-secondary)]'
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {opt.label}
              </button>
            );
          })}
        </div>
      </Card>

      {/* AI Model Configuration Status */}
      {modelStatus && (
        <Card className="p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold flex items-center gap-2">
              <Cpu className="h-4 w-4" /> YOLOv8 Road-Damage Model Status
            </h2>
            <span className="rounded-md border border-[var(--border-subtle)] px-2 py-0.5 text-[11px] font-medium">
              {modelStatus.status}
            </span>
          </div>
          <p className="text-xs leading-relaxed text-[var(--text-secondary)]">
            {modelStatus.message}
          </p>
          <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-3 text-[11px] text-[var(--text-muted)]">
            Weights directory: <code>backend/model_weights/</code>. Supported classes are dynamically read from the loaded model&apos;s metadata.
          </div>
        </Card>
      )}

      {/* Matching & Risk Scoring Weights */}
      <Card className="p-5 space-y-4">
        <div>
          <h2 className="text-sm font-semibold">
            Identity Matching & Risk Scoring Parameters
          </h2>
          <p className="text-xs text-[var(--text-muted)]">
            {isAdmin
              ? 'Adjust matching distance/score thresholds and normalized risk prioritization weights.'
              : 'Read-only view (Administrator role required to edit system parameters).'}
          </p>
        </div>

        <form onSubmit={handleSaveSettings} className="space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {settings.map((s) => (
              <div
                key={s.key}
                className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-3 space-y-1.5"
              >
                <label className="block font-mono text-[11px] font-semibold text-[var(--text-primary)]">
                  {s.key}
                </label>
                <p className="text-[11px] text-[var(--text-muted)]">{s.description}</p>
                <input
                  type="number"
                  step="any"
                  disabled={!isAdmin}
                  value={formValues[s.key] ?? ''}
                  onChange={(e) =>
                    setFormValues((prev) => ({ ...prev, [s.key]: e.target.value }))
                  }
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 py-1.5 text-xs tabular-nums outline-none disabled:opacity-60"
                />
              </div>
            ))}
          </div>

          {isAdmin && (
            <Button type="submit" size="sm" disabled={saving}>
              {saving ? 'Saving Parameters...' : 'Save Configuration'}
            </Button>
          )}
        </form>
      </Card>

      {/* Bhopal Demonstration Data Controls (Admin Only) */}
      {isAdmin && (
        <Card className="p-5 space-y-3">
          <h2 className="text-sm font-semibold">Demonstration Dataset Controls</h2>
          <p className="text-xs text-[var(--text-secondary)]">
            Load or remove the labeled Bhopal sample road-damage dataset (explicitly tagged as Sample Data so real field records remain untouched).
          </p>
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" size="sm" onClick={handleLoadSample} disabled={sampleBusy}>
              <Database className="h-3.5 w-3.5" />
              Load Bhopal Sample Dataset
            </Button>
            <Button
              variant="danger"
              size="sm"
              onClick={() => setConfirmClearOpen(true)}
              disabled={sampleBusy}
            >
              <Trash2 className="h-3.5 w-3.5" />
              Remove Sample Dataset
            </Button>
          </div>
        </Card>
      )}

      <ConfirmModal
        open={confirmClearOpen}
        title="Remove all Bhopal sample data?"
        description="Only records marked as Sample Data will be deleted. Real inspections and repairs created by your team are preserved."
        confirmLabel="Remove Sample Data"
        loading={sampleBusy}
        onConfirm={handleClearSample}
        onCancel={() => setConfirmClearOpen(false)}
      />
    </div>
  );
}
