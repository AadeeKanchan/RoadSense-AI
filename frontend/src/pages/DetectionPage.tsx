import { useEffect, useState } from 'react';
import {
  Film,
  Image as ImageIcon,
  Loader2,
  ScanSearch,
  Upload,
} from 'lucide-react';
import { apiRequest, ApiError } from '../services/api';
import { ObservationWizard } from '../components/ObservationWizard';
import { VideoInspectionSection } from '../components/VideoInspectionSection';
import {
  AlertBanner,
  Button,
  Card,
  SeverityBadge,
} from '../components/ui/Primitives';
import type { AnalyzeResult, ModelStatus } from '../types';

export function DetectionPage() {
  const [modelStatus, setModelStatus] = useState<ModelStatus | null>(null);
  const [selectedModel, setSelectedModel] = useState<string>('');
  const [confidence, setConfidence] = useState<number>(0.25);
  const [inputMode, setInputMode] = useState<'image' | 'video'>('image');

  const [file, setFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [analysis, setAnalysis] = useState<AnalyzeResult | null>(null);

  const [error, setError] = useState<string | null>(null);

  const loadModels = async () => {
    try {
      const mRes = await apiRequest<ModelStatus>('/detections/models');
      setModelStatus(mRes);
      if (mRes.active_model && !selectedModel) {
        setSelectedModel(mRes.active_model);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load detection workspace.');
    }
  };

  useEffect(() => {
    void loadModels();
  }, []);

  const handleFileChange = (picked: File | null) => {
    setError(null);
    setAnalysis(null);
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    if (!picked) {
      setFile(null);
      setPreviewUrl(null);
      return;
    }
    const validTypes = ['image/jpeg', 'image/png', 'image/webp'];
    if (!validTypes.includes(picked.type)) {
      setError('Unsupported format. Upload a JPG, JPEG, PNG, or WEBP image.');
      return;
    }
    if (picked.size > 10 * 1024 * 1024) {
      setError('Image exceeds the 10 MB maximum upload limit.');
      return;
    }
    setFile(picked);
    setPreviewUrl(URL.createObjectURL(picked));
  };

  const handleAnalyze = async () => {
    if (!file) {
      setError('Please select a road surface image first.');
      return;
    }
    setError(null);
    setAnalyzing(true);
    try {
      const form = new FormData();
      form.append('image', file);
      if (selectedModel) form.append('model_name', selectedModel);
      form.append('confidence', String(confidence));

      const res = await apiRequest<AnalyzeResult>('/detections/analyze', {
        method: 'POST',
        body: form,
      });
      setAnalysis(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Detection request failed.');
    } finally {
      setAnalyzing(false);
    }
  };

  const handleDiscard = () => {
    handleFileChange(null);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-[var(--text-primary)]">
            AI Road Damage Detection
          </h1>
          <p className="mt-0.5 text-xs text-[var(--text-secondary)]">
            Upload road imagery or survey video for YOLOv8 defect segmentation and guided observation recording.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="inline-flex rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-1 text-xs">
            <button
              type="button"
              onClick={() => setInputMode('image')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition-colors cursor-pointer ${
                inputMode === 'image'
                  ? 'bg-[var(--bg-card)] text-[var(--text-primary)]'
                  : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
              }`}
            >
              <ImageIcon className="h-3.5 w-3.5" />
              Image
            </button>
            <button
              type="button"
              onClick={() => setInputMode('video')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition-colors cursor-pointer ${
                inputMode === 'video'
                  ? 'bg-[var(--bg-card)] text-[var(--text-primary)]'
                  : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
              }`}
            >
              <Film className="h-3.5 w-3.5" />
              Video
            </button>
          </div>
          {modelStatus && (
            <div className="inline-flex items-center gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] px-3 py-1.5 text-xs">
              <span
                className={`h-2 w-2 rounded-full ${
                  modelStatus.status === 'ready'
                    ? 'bg-emerald-500'
                    : modelStatus.status === 'weights_missing'
                      ? 'bg-amber-500'
                      : 'bg-red-500'
                }`}
              />
              <span className="text-[var(--text-secondary)]">
                {modelStatus.active_model
                  ? `${modelStatus.active_model}${modelStatus.task === 'segment' ? ' (Seg)' : ''}`
                  : 'No weights loaded'}
              </span>
            </div>
          )}
        </div>
      </div>

      {inputMode === 'video' ? (
        <VideoInspectionSection
          modelStatus={modelStatus}
          selectedModel={selectedModel}
          confidence={confidence}
        />
      ) : (
        <>
          {modelStatus && modelStatus.status === 'weights_missing' && (
            <AlertBanner
              type="warning"
              title="Trained YOLOv8 Road-Damage Weights Missing"
              message={`${modelStatus.message} You can still upload and register an image below as a Manual Inspection observation without fabricated AI boxes.`}
            />
          )}
          {modelStatus && modelStatus.looks_like_generic_coco && (
            <AlertBanner
              type="warning"
              title="Generic COCO Model Detected"
              message={modelStatus.message}
            />
          )}
          {error && <AlertBanner type="error" message={error} onDismiss={() => setError(null)} />}

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            {/* Left: Photo Upload & AI Inference */}
            <div className="space-y-4 lg:col-span-6">
              <Card className="p-5 space-y-4">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                    Road Image & AI Detection
                  </h2>
                  <span className="text-[11px] text-[var(--text-muted)]">
                    JPG, PNG, WEBP · Max 10 MB
                  </span>
                </div>

                <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-4 py-6 text-center hover:border-[var(--text-secondary)] transition-colors">
                  <Upload className="mb-2 h-5 w-5 text-[var(--text-secondary)]" strokeWidth={1.65} />
                  <div className="text-xs font-medium text-[var(--text-primary)]">
                    {file ? file.name : 'Click to select a road surface image'}
                  </div>
                  <div className="mt-1 text-[11px] text-[var(--text-muted)]">
                    {file
                      ? `${(file.size / 1024).toFixed(1)} KB ready`
                      : 'Clear downward or angled view of pavement defect'}
                  </div>
                  <input
                    type="file"
                    accept=".jpg,.jpeg,.png,.webp"
                    className="hidden"
                    onChange={(e) => handleFileChange(e.target.files?.[0] || null)}
                  />
                </label>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div className="space-y-1">
                    <label className="block text-[11px] font-medium text-[var(--text-secondary)]">
                      Detection Model
                    </label>
                    <select
                      value={selectedModel}
                      onChange={(e) => setSelectedModel(e.target.value)}
                      disabled={!modelStatus || modelStatus.available_models.length === 0}
                      className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-3 py-2 text-xs text-[var(--text-primary)] outline-none disabled:opacity-60"
                    >
                      {modelStatus?.available_models.length ? (
                        modelStatus.available_models.map((m) => (
                          <option key={m.name} value={m.name}>
                            {m.display_name} ({m.size_mb} MB)
                          </option>
                        ))
                      ) : (
                        <option value="">No local .pt weights available</option>
                      )}
                    </select>
                  </div>

                  <div className="space-y-1">
                    <label className="flex items-center justify-between text-[11px] font-medium text-[var(--text-secondary)]">
                      <span>Confidence Threshold</span>
                      <span className="tabular-nums">{confidence.toFixed(2)}</span>
                    </label>
                    <input
                      type="range"
                      min={0.1}
                      max={0.85}
                      step={0.05}
                      value={confidence}
                      onChange={(e) => setConfidence(Number(e.target.value))}
                      className="w-full accent-[var(--text-primary)] mt-2"
                    />
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <Button onClick={handleAnalyze} disabled={!file || analyzing}>
                    {analyzing ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <ScanSearch className="h-4 w-4" strokeWidth={1.75} />
                    )}
                    {analyzing
                      ? 'Processing Image...'
                      : modelStatus?.ready
                        ? 'Run AI Detection'
                        : 'Validate & Register Image'}
                  </Button>
                  {(file || analysis) && (
                    <Button variant="ghost" onClick={handleDiscard}>
                      Discard
                    </Button>
                  )}
                </div>
              </Card>

              {/* Side-by-side image comparison */}
              {(previewUrl || analysis) && (
                <Card className="p-5 space-y-4">
                  <div className="flex items-center justify-between">
                    <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                      Detection Output
                    </h2>
                    {analysis && (
                      <span className="text-[11px] text-[var(--text-muted)] tabular-nums">
                        {analysis.image_dimensions.width}×{analysis.image_dimensions.height}px
                        {analysis.inference_time_ms > 0 && ` · ${analysis.inference_time_ms} ms`}
                      </span>
                    )}
                  </div>

                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <div className="space-y-1.5">
                      <div className="text-[11px] font-medium text-[var(--text-secondary)]">
                        Original Image
                      </div>
                      <div className="overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)]">
                        <img
                          src={analysis ? analysis.image_url : previewUrl || ''}
                          alt="Original road upload"
                          className="h-52 w-full object-contain"
                        />
                      </div>
                    </div>

                    <div className="space-y-1.5">
                      <div className="text-[11px] font-medium text-[var(--text-secondary)]">
                        {analysis?.task === 'segment'
                          ? 'Segmentation Mask'
                          : 'Annotated Output'}
                      </div>
                      <div className="flex h-52 items-center justify-center overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-secondary)]">
                        {analysis?.annotated_image_url ? (
                          <img
                            src={analysis.annotated_image_url}
                            alt="Annotated detections"
                            className="h-full w-full object-contain"
                          />
                        ) : (
                          <div className="px-4 text-center text-xs text-[var(--text-muted)]">
                            <ImageIcon className="mx-auto mb-1.5 h-5 w-5 opacity-60" />
                            {analysis?.status === 'weights_missing'
                              ? 'Weights missing; manual inspection enabled.'
                              : 'Run detection to inspect segmentation output.'}
                          </div>
                        )}
                      </div>
                    </div>
                  </div>

                  {analysis && (
                    <div className="space-y-2 border-t border-[var(--border-subtle)] pt-3">
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                        <span className="text-[var(--text-secondary)]">{analysis.message}</span>
                        <div className="flex items-center gap-2">
                          <span className="text-[var(--text-muted)]">AI Estimate:</span>
                          <SeverityBadge
                            severity={analysis.severity_assessment.predicted_severity}
                          />
                        </div>
                      </div>
                      <p className="text-[11px] text-[var(--text-muted)]">
                        {analysis.severity_assessment.disclaimer}
                      </p>
                    </div>
                  )}
                </Card>
              )}
            </div>

            {/* Right: 5-Step Sequential Observation Wizard */}
            <div className="lg:col-span-6">
              <ObservationWizard
                analysis={analysis}
                extraModelClasses={modelStatus?.supported_classes || []}
                onSaved={() => void loadModels()}
                onResetAll={handleDiscard}
              />
            </div>
          </div>
        </>
      )}
    </div>
  );
}
