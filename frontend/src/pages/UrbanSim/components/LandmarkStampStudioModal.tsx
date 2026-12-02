import {
    BgColorsOutlined,
    CameraOutlined,
    CheckCircleOutlined,
    CopyOutlined,
    DeleteOutlined,
    EyeOutlined,
    InboxOutlined,
    LinkOutlined,
    ReloadOutlined,
    RollbackOutlined,
    RotateRightOutlined,
    SaveOutlined,
    SlidersOutlined,
    ThunderboltOutlined,
    UploadOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Badge,
    Button,
    Card,
    Checkbox,
    Col,
    Collapse,
    Empty,
    Input,
    Modal,
    Popconfirm,
    Radio,
    Row,
    Segmented,
    Select,
    Slider,
    Space,
    Spin,
    Switch,
    Tabs,
    Tag,
    Typography,
    Upload,
    message,
} from "antd";
import type { UploadProps } from "antd";
import React, { useCallback, useEffect, useMemo, useState } from "react";
import { fetchCustom } from "../../../components/fetch";
import {
    type Model3DPresetSpec,
    type Model3DRoofStyle,
    type Model3DWindowStyle,
    type ParametricBuilding3DSpec,
    type StampCatalogResponse,
    type StampGenerateResponse,
    type StampPresetItem,
    type StampProviderModelsResponse,
    urbanSimApi,
    type UrbanSimZone,
} from "../../../services/urbanSimApi";
import {
    prepareReferencePhotoDataUrl,
    processStampDataUrlToBlob,
} from "../utils/isometricStampLoader";
import {
    default3DSpecForZoneType,
    normalizeClient3DSpec,
} from "../utils/threeDioramaBuilder";

const MiniBuilding3DPreview = React.lazy(() => import("./MiniBuilding3DPreview"));

const { Text } = Typography;
const { TextArea } = Input;

const CHECKERBOARD_BG: React.CSSProperties = {
    backgroundImage:
        "linear-gradient(45deg, #f1f5f9 25%, transparent 25%), " +
        "linear-gradient(-45deg, #f1f5f9 25%, transparent 25%), " +
        "linear-gradient(45deg, transparent 75%, #f1f5f9 75%), " +
        "linear-gradient(-45deg, transparent 75%, #f1f5f9 75%)",
    backgroundSize: "16px 16px",
    backgroundPosition: "0 0, 0 8px, 8px -8px, -8px 0px",
    backgroundColor: "#ffffff",
};

interface StampAuthThumbProps {
    src: string;
    alt: string;
    size?: number;
}

const StampAuthThumb: React.FC<StampAuthThumbProps> = ({ src, alt, size = 34 }) => {
    const [fetched, setFetched] = useState<{ src: string; url: string } | null>(null);
    const isDirect = Boolean(src && (src.startsWith("data:") || src.startsWith("blob:")));

    useEffect(() => {
        if (!src || isDirect) {
            return;
        }
        let cancelled = false;
        let createdUrl: string | null = null;
        void fetchCustom(src)
            .then(async (res) => {
                if (!res.ok) return;
                const blob = await res.blob();
                if (cancelled) return;
                createdUrl = URL.createObjectURL(blob);
                setFetched({ src, url: createdUrl });
            })
            .catch(() => {
                if (!cancelled) setFetched(null);
            });
        return () => {
            cancelled = true;
            if (createdUrl) URL.revokeObjectURL(createdUrl);
        };
    }, [src, isDirect]);

    const blobUrl = !src ? null : isDirect ? src : fetched?.src === src ? fetched.url : null;

    if (!blobUrl) {
        return (
            <div
                style={{
                    width: size,
                    height: size,
                    borderRadius: 6,
                    background: "#f1f5f9",
                    border: "1px solid #e2e8f0",
                    flexShrink: 0,
                }}
            />
        );
    }

    return (
        <div
            style={{
                width: size,
                height: size,
                borderRadius: 6,
                border: "1px solid #cbd5e1",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                overflow: "hidden",
                flexShrink: 0,
                ...CHECKERBOARD_BG,
            }}
        >
            <img
                src={blobUrl}
                alt={alt}
                style={{ maxWidth: "92%", maxHeight: "92%", objectFit: "contain" }}
            />
        </div>
    );
};

function formatSourceTag(source?: string | null, model?: string | null): { text: string; color: string } {
    if (source === "ai_raster_ref") return { text: model ? `${model} · Ảnh thật` : "AI PNG · Ảnh thật", color: "magenta" };
    if (source === "ai_svg_ref") return { text: model ? `${model} · Ảnh thật` : "AI SVG · Ảnh thật", color: "cyan" };
    if (source === "ai_raster") return { text: model || "AI PNG", color: "purple" };
    if (source === "ai_svg") return { text: model || "AI SVG", color: "geekblue" };
    if (source === "preset") return { text: "Mẫu sẵn", color: "green" };
    if (source === "upload") return { text: "Tải lên", color: "gold" };
    return { text: "Nấc 1 Mặc định", color: "default" };
}

function formatRefStrategyBadge(strategy?: string): { text: string; color: string } | null {
    if (strategy === "images_edits") return { text: "Ảnh thật → /images/edits", color: "magenta" };
    if (strategy === "vision_guided_generations") return { text: "Vision → /images/generations", color: "volcano" };
    if (strategy === "multimodal_svg") return { text: "Vision → Vector SVG 2:1", color: "cyan" };
    return null;
}

export interface LandmarkStampStudioModalProps {
    open: boolean;
    projectId: string;
    initialZoneId?: string | null;
    onClose: () => void;
    onStampsUpdated?: (updatedZone?: UrbanSimZone) => void;
}

export const LandmarkStampStudioModal: React.FC<LandmarkStampStudioModalProps> = ({
    open,
    projectId,
    initialZoneId = null,
    onClose,
    onStampsUpdated,
}) => {
    const [loadingInit, setLoadingInit] = useState(false);
    const [zones, setZones] = useState<UrbanSimZone[]>([]);
    const [selectedZoneId, setSelectedZoneId] = useState<string>("");
    const [catalog, setCatalog] = useState<StampCatalogResponse | null>(null);
    const [providerModels, setProviderModels] = useState<StampProviderModelsResponse | null>(null);
    const [loadingModels, setLoadingModels] = useState(false);

    // Tab AI config
    const [activeTab, setActiveTab] = useState<string>("ai");
    const [selectedConfigId, setSelectedConfigId] = useState<string>("__default__");
    const [selectedModel, setSelectedModel] = useState<string>("");
    const [manualModelInput, setManualModelInput] = useState<string>("");
    const [generationMode, setGenerationMode] = useState<"auto" | "raster" | "svg">("auto");
    const [artStyle, setArtStyle] = useState<"simile_pixel" | "illustrated_25d">("simile_pixel");
    const [customPrompt, setCustomPrompt] = useState<string>("");
    const [refPhotoUrl, setRefPhotoUrl] = useState<string | null>(null);
    const [refPhotoDims, setRefPhotoDims] = useState<{ w: number; h: number } | null>(null);
    const [refPhotoName, setRefPhotoName] = useState<string>("");
    const [refFidelity, setRefFidelity] = useState<"balanced" | "strict" | "creative">("balanced");
    const [analyzingRef, setAnalyzingRef] = useState(false);
    const [removeFlatBg, setRemoveFlatBg] = useState<boolean>(true);
    const [generating, setGenerating] = useState(false);
    const [applying, setApplying] = useState(false);
    const [preview, setPreview] = useState<StampGenerateResponse | null>(null);
    const [errorText, setErrorText] = useState<string | null>(null);

    // Tab upload pending file
    const [uploadPreviewUrl, setUploadPreviewUrl] = useState<string | null>(null);
    const [uploadFileName, setUploadFileName] = useState<string>("");
    const [uploadCleanBg, setUploadCleanBg] = useState<boolean>(true);

    // Footer transform & 4-angle views
    const [scaleVal, setScaleVal] = useState<number>(1.0);
    const [anchorYVal, setAnchorYVal] = useState<number>(0.85);
    const [savingTransform, setSavingTransform] = useState(false);
    const [generating4Angles, setGenerating4Angles] = useState(false);
    const [uploadingAngle, setUploadingAngle] = useState<0 | 90 | 180 | 270 | null>(null);

    // Tab 3D (Nấc 3B-1)
    const [specDraft, setSpecDraft] = useState<ParametricBuilding3DSpec>(() =>
        default3DSpecForZoneType("OTHER")
    );
    const [prompt3d, setPrompt3d] = useState<string>("");
    const [useExistingStampRef, setUseExistingStampRef] = useState<boolean>(true);
    const [generating3d, setGenerating3d] = useState<boolean>(false);
    const [saving3d, setSaving3d] = useState<boolean>(false);
    const [uploadingGlb, setUploadingGlb] = useState<boolean>(false);
    const [model3dLastNote, setModel3dLastNote] = useState<string | null>(null);
    const [model3dUsedModel, setModel3dUsedModel] = useState<string>("");

    const syncZone3DDraft = useCallback((zone: UrbanSimZone) => {
        setSpecDraft(normalizeClient3DSpec(zone.model_3d_spec, zone.zone_type));
        setModel3dLastNote(null);
        setModel3dUsedModel(zone.model_3d_model || "");
    }, []);

    const activeZone = useMemo(
        () => zones.find((z) => z.id === selectedZoneId) || zones[0] || null,
        [zones, selectedZoneId]
    );

    const loadModelsForProvider = useCallback(
        async (cfgId: string, preferredOverride?: string | null) => {
            if (!projectId) return;
            setLoadingModels(true);
            try {
                const res = await urbanSimApi.getStampProviderModels(
                    projectId,
                    cfgId === "__default__" ? undefined : cfgId
                );
                setProviderModels(res);
                const allAvailable = [...res.image_models, ...res.llm_svg_models];
                const candidate =
                    (preferredOverride || "").trim() ||
                    res.default_model ||
                    res.image_models[0] ||
                    res.llm_svg_models[0] ||
                    "";
                if (candidate) {
                    setSelectedModel(candidate);
                    if (!allAvailable.includes(candidate)) {
                        setManualModelInput(candidate);
                    }
                }
            } catch (err) {
                message.warning(
                    err instanceof Error ? err.message : "Không dò được danh sách model từ Provider."
                );
            } finally {
                setLoadingModels(false);
            }
        },
        [projectId]
    );

    useEffect(() => {
        if (!open || !projectId) return;
        let cancelled = false;

        const runInit = async () => {
            setLoadingInit(true);
            setErrorText(null);
            setPreview(null);
            setUploadPreviewUrl(null);
            setRefPhotoUrl(null);
            setRefPhotoDims(null);
            setRefPhotoName("");
            try {
                const [zoneRes, catRes] = await Promise.all([
                    urbanSimApi.listZones(projectId),
                    urbanSimApi.getStampCatalog(projectId),
                ]);
                if (cancelled) return;
                const zList = zoneRes.items || [];
                setZones(zList);
                setCatalog(catRes);

                const targetZone =
                    (initialZoneId && zList.find((z) => z.id === initialZoneId)) || zList[0];
                if (targetZone) {
                    setSelectedZoneId(targetZone.id);
                    setScaleVal(
                        typeof targetZone.stamp_scale === "number" ? targetZone.stamp_scale : 1.0
                    );
                    setAnchorYVal(
                        typeof targetZone.stamp_anchor_y === "number"
                            ? targetZone.stamp_anchor_y
                            : 0.85
                    );
                    syncZone3DDraft(targetZone);
                }

                const cfgId = catRes.stamp_llm_config_id || "__default__";
                setSelectedConfigId(cfgId);
                void loadModelsForProvider(cfgId, catRes.stamp_model_override);
            } catch (err) {
                if (!cancelled) {
                    setErrorText(
                        err instanceof Error
                            ? err.message
                            : "Không tải được Studio Landmark Stamp."
                    );
                }
            } finally {
                if (!cancelled) setLoadingInit(false);
            }
        };

        const timer = window.setTimeout(() => {
            void runInit();
        }, 0);

        return () => {
            cancelled = true;
            window.clearTimeout(timer);
        };
    }, [open, projectId, initialZoneId, loadModelsForProvider, syncZone3DDraft]);

    const handleSelectZone = (zone: UrbanSimZone) => {
        setSelectedZoneId(zone.id);
        setPreview(null);
        setUploadPreviewUrl(null);
        setRefPhotoUrl(null);
        setRefPhotoDims(null);
        setRefPhotoName("");
        setErrorText(null);
        setScaleVal(typeof zone.stamp_scale === "number" ? zone.stamp_scale : 1.0);
        setAnchorYVal(typeof zone.stamp_anchor_y === "number" ? zone.stamp_anchor_y : 0.85);
        syncZone3DDraft(zone);
    };

    const loadReferenceBlob = useCallback(async (blob: Blob, name: string) => {
        if (blob.size > 10 * 1024 * 1024) {
            message.error("Ảnh tham chiếu vượt quá 10MB.");
            return;
        }
        try {
            const prepared = await prepareReferencePhotoDataUrl(blob, 1024);
            setRefPhotoUrl(prepared.dataUrl);
            setRefPhotoDims({ w: prepared.width, h: prepared.height });
            setRefPhotoName(name);
            setPreview(null);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không đọc được ảnh tham chiếu.");
        }
    }, []);

    useEffect(() => {
        if (!open) return;
        const onPaste = (e: ClipboardEvent) => {
            const items = e.clipboardData?.items;
            if (!items) return;
            for (const item of Array.from(items)) {
                if (item.type.startsWith("image/")) {
                    const blob = item.getAsFile();
                    if (!blob) continue;
                    e.preventDefault();
                    if (activeTab === "upload") {
                        const reader = new FileReader();
                        reader.onload = () => {
                            setUploadPreviewUrl(String(reader.result || ""));
                            setUploadFileName("clipboard.png");
                            message.success("Đã dán ảnh từ Clipboard vào mục Tải lên.");
                        };
                        reader.readAsDataURL(blob);
                    } else {
                        setActiveTab("ai");
                        void loadReferenceBlob(blob, "clipboard.png").then(() => {
                            message.success("Đã dán ảnh thực tế từ Clipboard làm ảnh tham chiếu.");
                        });
                    }
                    break;
                }
            }
        };
        window.addEventListener("paste", onPaste);
        return () => window.removeEventListener("paste", onPaste);
    }, [open, activeTab, loadReferenceBlob]);

    const handleBeforeUploadReference: UploadProps["beforeUpload"] = (file) => {
        void loadReferenceBlob(file, file.name);
        return false;
    };

    const handleAnalyzeReferencePhoto = async () => {
        if (!activeZone || !refPhotoUrl) return;
        setAnalyzingRef(true);
        setErrorText(null);
        try {
            const res = await urbanSimApi.analyzeZoneStampReference(projectId, activeZone.id, {
                llm_config_id: selectedConfigId === "__default__" ? undefined : selectedConfigId,
                model_override:
                    effectiveModelToUse && !/image|dall-e|imagen|flux/i.test(effectiveModelToUse)
                        ? effectiveModelToUse
                        : undefined,
                reference_image_data_url: refPhotoUrl,
            });
            setCustomPrompt(res.architectural_summary);
            message.success(`Đã phân tích ảnh thực tế bằng ${res.model_used} và điền vào ô mô tả.`);
        } catch (err) {
            const msg = err instanceof Error ? err.message : "Không thể phân tích ảnh tham chiếu.";
            setErrorText(msg);
            message.error(msg);
        } finally {
            setAnalyzingRef(false);
        }
    };

    const buildAiStudioPromptText = () => {
        if (!activeZone) return "";
        const styleTxt =
            artStyle === "simile_pixel"
                ? "Simile-inspired crisp miniature 2:1 isometric pixel-illustrated diorama sprite (dark 1px architectural outline, rich roof & facade details)"
                : "Clean modern illustrated 2.5D architectural isometric miniature asset (crisp edges, warm top-left daylight)";
        const extra = customPrompt.trim() ? ` Key architectural traits: ${customPrompt.trim()}.` : "";
        const refNote = refPhotoUrl
            ? ` Convert the building in my attached real photo cleanly (${refFidelity} fidelity) into this isolated 2:1 isometric viewpoint.`
            : "";
        return (
            `Create ONE single isolated architectural landmark in strict 2:1 true isometric projection (26.565° edges, facing bottom-right SE). ` +
            `Building: "${activeZone.name}" (${activeZone.zone_type}) — ${activeZone.description || "Urban landmark"}. ` +
            `Style: ${styleTxt}.${refNote}${extra} ` +
            `REQUIREMENTS: PURE TRANSPARENT BACKGROUND (PNG), no surrounding roads/grass block/sky/cars/people, centered with ~12% margin, NO text or watermarks.`
        );
    };

    const handleCopyAiStudioPrompt = async () => {
        const text = buildAiStudioPromptText();
        if (!text) return;
        try {
            await navigator.clipboard.writeText(text);
            message.success("Đã sao chép Prompt chuẩn Isometric 2:1. Hãy dán kèm ảnh thật vào Google AI Studio!");
        } catch {
            message.info(text);
        }
    };

    const mergeUpdatedZone = (updated: UrbanSimZone) => {
        setZones((prev) => prev.map((z) => (z.id === updated.id ? updated : z)));
        setScaleVal(typeof updated.stamp_scale === "number" ? updated.stamp_scale : 1.0);
        setAnchorYVal(typeof updated.stamp_anchor_y === "number" ? updated.stamp_anchor_y : 0.85);
        onStampsUpdated?.(updated);
    };

    const effectiveModelToUse = (manualModelInput || selectedModel || "").trim();

    const handleGeneratePreview = async () => {
        if (!activeZone) return;
        setGenerating(true);
        setErrorText(null);
        try {
            const res = await urbanSimApi.generateZoneStampPreview(projectId, activeZone.id, {
                llm_config_id: selectedConfigId === "__default__" ? undefined : selectedConfigId,
                model_override: effectiveModelToUse || undefined,
                generation_mode: generationMode,
                art_style: artStyle,
                custom_prompt: customPrompt.trim(),
                reference_image_data_url: refPhotoUrl || undefined,
                reference_fidelity: refFidelity,
            });
            setPreview(res);
            message.success(`Đã sinh bản xem trước từ model ${res.model_used}.`);
        } catch (err) {
            const msg = err instanceof Error ? err.message : "Lỗi gọi AI sinh Landmark.";
            setErrorText(msg);
            message.error(msg);
        } finally {
            setGenerating(false);
        }
    };

    const handleApplyAiPreview = async () => {
        if (!activeZone || !preview) return;
        setApplying(true);
        setErrorText(null);
        try {
            const processed = await processStampDataUrlToBlob(preview.preview_data_url, {
                removeFlatBg: preview.generation_mode.startsWith("ai_raster") ? removeFlatBg : false,
            });
            const fname = `${activeZone.zone_key.toLowerCase()}_${Date.now()}.${processed.filenameExt}`;
            const res = await urbanSimApi.uploadZoneStamp(
                projectId,
                activeZone.id,
                processed.blob,
                fname,
                {
                    stamp_scale: scaleVal,
                    stamp_anchor_x: 0.5,
                    stamp_anchor_y: anchorYVal,
                    stamp_source: preview.generation_mode || "ai_svg",
                    stamp_prompt: customPrompt.trim() || preview.prompt_used.slice(0, 300),
                    stamp_model: preview.model_used,
                }
            );
            // Lưu preference Provider/Model cho lần mở sau của dự án
            void urbanSimApi.updateProjectStampSettings(projectId, {
                stamp_llm_config_id: selectedConfigId === "__default__" ? null : selectedConfigId,
                stamp_model_override: preview.model_used || null,
            });
            mergeUpdatedZone(res.zone);
            setPreview(null);
            message.success(`Đã gắn Landmark AI lên "${activeZone.name}" (${preview.model_used}).`);
        } catch (err) {
            const msg = err instanceof Error ? err.message : "Không thể lưu Stamp AI.";
            setErrorText(msg);
            message.error(msg);
        } finally {
            setApplying(false);
        }
    };

    const handleGenerate4Angles = async () => {
        if (!activeZone || !activeZone.stamp_image_url) return;
        setGenerating4Angles(true);
        setErrorText(null);
        try {
            const res = await urbanSimApi.generateZoneStamp4Angles(projectId, activeZone.id, {
                llm_config_id: selectedConfigId === "__default__" ? undefined : selectedConfigId,
                model_override: effectiveModelToUse || undefined,
                art_style: artStyle,
                angles: [90, 180, 270],
            });
            mergeUpdatedZone(res.zone);
            const okList = res.generated_angles || [];
            const failKeys = Object.keys(res.failed_angles || {});
            if (failKeys.length > 0) {
                message.warning(
                    `Đã sinh góc ${okList.join("°, ")}° (${res.model_used}); lỗi ở góc ${failKeys.join("°, ")}°.`
                );
            } else {
                message.success(
                    `Đã sinh đủ các góc ${okList.join("°, ")}° cho "${activeZone.name}" bằng ${res.model_used}.`
                );
            }
        } catch (err) {
            const msg = err instanceof Error ? err.message : "Sinh bộ 4 góc thất bại.";
            setErrorText(msg);
            message.error(msg);
        } finally {
            setGenerating4Angles(false);
        }
    };

    const handleUploadSingleAngle = (angle: 90 | 180 | 270, file: File) => {
        if (!activeZone || !activeZone.stamp_image_url) return false;
        if (file.size > 5 * 1024 * 1024) {
            message.error("Ảnh Stamp vượt quá 5MB.");
            return Upload.LIST_IGNORE;
        }
        setUploadingAngle(angle);
        const reader = new FileReader();
        reader.onload = () => {
            const dataUrl = String(reader.result || "");
            const isSvg = dataUrl.startsWith("data:image/svg+xml") || file.name.toLowerCase().endsWith(".svg");
            void processStampDataUrlToBlob(dataUrl, { removeFlatBg: !isSvg })
                .then((processed) =>
                    urbanSimApi.uploadZoneStamp(
                        projectId,
                        activeZone.id,
                        processed.blob,
                        `${activeZone.zone_key.toLowerCase()}_a${angle}.${processed.filenameExt}`,
                        {
                            angle,
                            stamp_scale: scaleVal,
                            stamp_anchor_x: 0.5,
                            stamp_anchor_y: anchorYVal,
                        }
                    )
                )
                .then((res) => {
                    mergeUpdatedZone(res.zone);
                    message.success(`Đã cập nhật góc ${angle}° cho "${activeZone.name}".`);
                })
                .catch((err) => {
                    message.error(err instanceof Error ? err.message : `Tải góc ${angle}° thất bại.`);
                })
                .finally(() => setUploadingAngle(null));
        };
        reader.readAsDataURL(file);
        return false;
    };

    const handleApplyPreset = async (preset: StampPresetItem) => {
        if (!activeZone) return;
        setApplying(true);
        setErrorText(null);
        try {
            const res = await urbanSimApi.applyZoneStampPreset(projectId, activeZone.id, {
                preset_id: preset.id,
                stamp_scale: preset.recommended_scale,
                stamp_anchor_x: preset.anchor_x,
                stamp_anchor_y: preset.anchor_y,
            });
            mergeUpdatedZone(res.zone);
            message.success(`Đã áp dụng mẫu "${preset.label}" cho "${activeZone.name}".`);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Áp dụng mẫu thất bại.");
        } finally {
            setApplying(false);
        }
    };

    const handleBeforeUploadFile: UploadProps["beforeUpload"] = (file) => {
        if (file.size > 5 * 1024 * 1024) {
            message.error("Ảnh Stamp vượt quá 5MB.");
            return Upload.LIST_IGNORE;
        }
        const reader = new FileReader();
        reader.onload = () => {
            setUploadPreviewUrl(String(reader.result || ""));
            setUploadFileName(file.name);
        };
        reader.readAsDataURL(file);
        return false;
    };

    const handleConfirmUpload = async () => {
        if (!activeZone || !uploadPreviewUrl) return;
        setApplying(true);
        try {
            const isSvg =
                uploadPreviewUrl.startsWith("data:image/svg+xml") ||
                uploadFileName.toLowerCase().endsWith(".svg");
            const processed = await processStampDataUrlToBlob(uploadPreviewUrl, {
                removeFlatBg: !isSvg && uploadCleanBg,
            });
            const fname = `${activeZone.zone_key.toLowerCase()}_upload.${processed.filenameExt}`;
            const res = await urbanSimApi.uploadZoneStamp(
                projectId,
                activeZone.id,
                processed.blob,
                fname,
                {
                    stamp_scale: scaleVal,
                    stamp_anchor_x: 0.5,
                    stamp_anchor_y: anchorYVal,
                    stamp_source: "upload",
                    stamp_prompt: uploadFileName,
                    stamp_model: "local_upload",
                }
            );
            mergeUpdatedZone(res.zone);
            setUploadPreviewUrl(null);
            message.success(`Đã tải Stamp cho "${activeZone.name}".`);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Tải Stamp thất bại.");
        } finally {
            setApplying(false);
        }
    };

    const handleSaveTransform = async () => {
        if (!activeZone || !activeZone.stamp_image_url) return;
        setSavingTransform(true);
        try {
            const res = await urbanSimApi.updateZoneStampTransform(projectId, activeZone.id, {
                stamp_scale: scaleVal,
                stamp_anchor_y: anchorYVal,
            });
            mergeUpdatedZone(res.zone);
            message.success(`Đã lưu căn chỉnh cho "${activeZone.name}".`);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Lưu căn chỉnh thất bại.");
        } finally {
            setSavingTransform(false);
        }
    };

    const handleRevertToDefault = async () => {
        if (!activeZone) return;
        setSavingTransform(true);
        try {
            const res = await urbanSimApi.deleteZoneStamp(projectId, activeZone.id);
            mergeUpdatedZone(res.zone);
            setPreview(null);
            message.success(`Đã hoàn "${activeZone.name}" về khối 2.5D Nấc 1 mặc định.`);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Hoàn về mặc định thất bại.");
        } finally {
            setSavingTransform(false);
        }
    };

    const handleGenerate3DBlueprint = async () => {
        if (!activeZone) return;
        setGenerating3d(true);
        setErrorText(null);
        try {
            const res = await urbanSimApi.generateZone3DBlueprint(projectId, activeZone.id, {
                prompt: prompt3d.trim() || undefined,
                llm_config_id: selectedConfigId === "__default__" ? undefined : selectedConfigId,
                model: effectiveModelToUse || undefined,
                reference_image_base64: refPhotoUrl || undefined,
                use_existing_stamp_as_reference:
                    !refPhotoUrl && useExistingStampRef && Boolean(activeZone.stamp_image_url),
                auto_save: false,
            });
            setSpecDraft(normalizeClient3DSpec(res.spec, activeZone.zone_type));
            setModel3dUsedModel(res.model_used || effectiveModelToUse || "");
            const refTag = res.used_reference_image ? " (có tham chiếu ảnh Vision)" : "";
            setModel3dLastNote(
                res.raw_warning
                    ? `⚠️ ${res.raw_warning}`
                    : `Đã sinh bản vẽ 3D bằng ${res.model_used}${refTag}.`
            );
            message.success(`Đã sinh bản vẽ 3D cho "${activeZone.name}". Bấm "Áp dụng Bản vẽ 3D" để lưu.`);
        } catch (err) {
            const msg = err instanceof Error ? err.message : "Sinh bản vẽ 3D bằng LLM thất bại.";
            setErrorText(msg);
            message.error(msg);
        } finally {
            setGenerating3d(false);
        }
    };

    const handleApply3DSpec = async () => {
        if (!activeZone) return;
        setSaving3d(true);
        setErrorText(null);
        try {
            const res = await urbanSimApi.saveZone3DSpec(projectId, activeZone.id, {
                spec: specDraft,
                model_3d_source: "llm_parametric",
                model_3d_model: model3dUsedModel || effectiveModelToUse || undefined,
            });
            mergeUpdatedZone(res.zone);
            if (res.spec) {
                setSpecDraft(normalizeClient3DSpec(res.spec, res.zone.zone_type));
            }
            message.success(`Đã áp dụng mô hình 3D cho "${activeZone.name}".`);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Lưu bản vẽ 3D thất bại.");
        } finally {
            setSaving3d(false);
        }
    };

    const handleApply3DPreset = async (preset: Model3DPresetSpec) => {
        if (!activeZone) return;
        setSaving3d(true);
        setErrorText(null);
        try {
            const res = await urbanSimApi.saveZone3DSpec(projectId, activeZone.id, {
                preset_id: preset.id,
            });
            mergeUpdatedZone(res.zone);
            setSpecDraft(normalizeClient3DSpec(res.spec || preset.spec, activeZone.zone_type));
            setModel3dUsedModel(preset.label);
            message.success(`Đã áp dụng mẫu 3D "${preset.label}".`);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Áp dụng mẫu 3D thất bại.");
        } finally {
            setSaving3d(false);
        }
    };

    const handleUseBillboard3D = async () => {
        if (!activeZone || !activeZone.stamp_image_url) return;
        setSaving3d(true);
        setErrorText(null);
        try {
            const res = await urbanSimApi.saveZone3DSpec(projectId, activeZone.id, {
                spec: specDraft,
                model_3d_source: "stamp_billboard",
            });
            mergeUpdatedZone(res.zone);
            message.success(`Đã bật chế độ Billboard 4 góc Stamp trong không gian 3D cho "${activeZone.name}".`);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Bật chế độ Billboard 3D thất bại.");
        } finally {
            setSaving3d(false);
        }
    };

    const handleUpload3DGlb = async (file: File) => {
        if (!activeZone) return;
        if (!file.name.toLowerCase().endsWith(".glb")) {
            message.error("Chỉ hỗ trợ tệp định dạng .glb (Binary glTF 2.0).");
            return;
        }
        if (file.size > 15 * 1024 * 1024) {
            message.error("Tệp .glb vượt quá giới hạn 15MB.");
            return;
        }
        setUploadingGlb(true);
        setErrorText(null);
        try {
            const res = await urbanSimApi.uploadZone3DGlb(projectId, activeZone.id, file, file.name);
            mergeUpdatedZone(res.zone);
            message.success(`Đã tải mô hình .glb "${file.name}" cho "${activeZone.name}".`);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Tải tệp .glb thất bại.");
        } finally {
            setUploadingGlb(false);
        }
    };

    const handleDelete3DModel = async () => {
        if (!activeZone) return;
        setSaving3d(true);
        try {
            const res = await urbanSimApi.deleteZone3DModel(projectId, activeZone.id);
            mergeUpdatedZone(res.zone);
            syncZone3DDraft(res.zone);
            message.success(`Đã gỡ cấu hình 3D riêng của "${activeZone.name}" về mặc định theo loại khu.`);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Gỡ cấu hình 3D thất bại.");
        } finally {
            setSaving3d(false);
        }
    };

    const providerOptions = useMemo(() => {
        const list: Array<{ label: string; value: string }> = [
            { label: "Mặc định theo cấu hình Dự án / Hệ thống (.env)", value: "__default__" },
        ];
        for (const p of catalog?.providers || []) {
            const first = p.config?.[0];
            const metaText = first?.provider
                ? ` (${first.provider}${first.model ? ` · ${first.model}` : ""})`
                : "";
            list.push({
                label: `${p.name}${metaText}`,
                value: p.id,
            });
        }
        return list;
    }, [catalog]);

    const sortedPresets = useMemo(() => {
        const list = [...(catalog?.presets || [])];
        if (!activeZone) return list;
        return list.sort((a, b) => {
            const aMatch = a.zone_types.includes(activeZone.zone_type) ? 1 : 0;
            const bMatch = b.zone_types.includes(activeZone.zone_type) ? 1 : 0;
            return bMatch - aMatch;
        });
    }, [catalog, activeZone]);

    return (
        <Modal
            open={open}
            onCancel={onClose}
            footer={null}
            width={1020}
            destroyOnClose
            data-testid="landmark-stamp-studio-modal"
            title={
                <Space wrap>
                    <BgColorsOutlined style={{ color: "#6366f1" }} />
                    <span>Studio Nâng cấp Công trình 2.5D (Tùy chọn Nấc 2B)</span>
                    <Tag color="geekblue">Giữ nguyên 100% KPI &amp; Tọa độ Nấc 1</Tag>
                </Space>
            }
        >
            {loadingInit ? (
                <div style={{ textAlign: "center", padding: 48 }}>
                    <Spin tip="Đang tải danh sách Khu vực & Cấu hình AI Provider..." />
                </div>
            ) : zones.length === 0 ? (
                <Empty description="Dự án chưa có Khu vực (Zone) nào." />
            ) : (
                <Row gutter={[16, 16]}>
                    {/* Cột trái: Danh sách Khu vực */}
                    <Col xs={24} md={8}>
                        <Card
                            size="small"
                            title={`Chọn Khu vực (${zones.length})`}
                            styles={{ body: { padding: 8, maxHeight: 540, overflowY: "auto" } }}
                        >
                            <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                {zones.map((z) => {
                                    const selected = activeZone?.id === z.id;
                                    const srcMeta = formatSourceTag(z.stamp_source, z.stamp_model);
                                    return (
                                        <div
                                            key={z.id}
                                            data-testid={`studio-zone-item-${z.zone_key}`}
                                            role="button"
                                            tabIndex={0}
                                            onClick={() => handleSelectZone(z)}
                                            onKeyDown={(e) => {
                                                if (e.key === "Enter" || e.key === " ") {
                                                    e.preventDefault();
                                                    handleSelectZone(z);
                                                }
                                            }}
                                            style={{
                                                display: "flex",
                                                alignItems: "center",
                                                gap: 10,
                                                padding: "8px 10px",
                                                borderRadius: 8,
                                                cursor: "pointer",
                                                border: selected
                                                    ? "1.5px solid #4f46e5"
                                                    : "1px solid #e2e8f0",
                                                background: selected ? "#eef2ff" : "#ffffff",
                                            }}
                                        >
                                            {z.stamp_image_url ? (
                                                <StampAuthThumb src={z.stamp_image_url} alt={z.name} />
                                            ) : (
                                                <div
                                                    style={{
                                                        width: 34,
                                                        height: 34,
                                                        borderRadius: 6,
                                                        background: "#f8fafc",
                                                        border: "1px dashed #cbd5e1",
                                                        display: "flex",
                                                        alignItems: "center",
                                                        justifyContent: "center",
                                                        fontSize: 15,
                                                        flexShrink: 0,
                                                    }}
                                                >
                                                    🏢
                                                </div>
                                            )}
                                            <div style={{ minWidth: 0, flex: 1 }}>
                                                <Text
                                                    strong
                                                    ellipsis
                                                    style={{ display: "block", fontSize: 13 }}
                                                >
                                                    {z.name}
                                                </Text>
                                                <Space size={4} wrap style={{ marginTop: 2 }}>
                                                    <Tag style={{ margin: 0, fontSize: 10 }}>{z.zone_type}</Tag>
                                                    <Tag
                                                        color={srcMeta.color}
                                                        style={{ margin: 0, fontSize: 10 }}
                                                    >
                                                        {srcMeta.text}
                                                    </Tag>
                                                    {z.stamp_image_url && (() => {
                                                        const cnt = Math.max(
                                                            1,
                                                            Object.keys(z.stamp_angle_urls || {}).length
                                                        );
                                                        return (
                                                            <Tag
                                                                color={cnt >= 4 ? "green" : "default"}
                                                                style={{ margin: 0, fontSize: 10 }}
                                                            >
                                                                {cnt}/4 góc
                                                            </Tag>
                                                        );
                                                    })()}
                                                    {z.model_3d_source && (
                                                        <Tag color="purple" style={{ margin: 0, fontSize: 10 }}>
                                                            {z.model_3d_source === "glb_upload"
                                                                ? "GLB 3D"
                                                                : z.model_3d_source === "stamp_billboard"
                                                                  ? "4-View 3D"
                                                                  : "LLM 3D"}
                                                        </Tag>
                                                    )}
                                                </Space>
                                            </div>
                                        </div>
                                    );
                                })}
                            </Space>
                        </Card>
                    </Col>

                    {/* Cột phải: Xưởng thiết kế AI / Kho mẫu / Upload */}
                    <Col xs={24} md={16}>
                        {activeZone && (
                            <Space direction="vertical" size={12} style={{ width: "100%" }}>
                                <Card size="small" styles={{ body: { padding: "10px 14px" } }}>
                                    <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                                        <Space>
                                            {activeZone.stamp_image_url && (
                                                <StampAuthThumb
                                                    src={activeZone.stamp_image_url}
                                                    alt={activeZone.name}
                                                    size={42}
                                                />
                                            )}
                                            <div>
                                                <Text strong style={{ fontSize: 15 }}>
                                                    {activeZone.name}
                                                </Text>
                                                <div>
                                                    <Text type="secondary" style={{ fontSize: 12 }}>
                                                        {activeZone.zone_key} ·{" "}
                                                        {activeZone.description || "Công trình đô thị"}
                                                    </Text>
                                                </div>
                                            </div>
                                        </Space>
                                        <Badge
                                            status={activeZone.stamp_image_url ? "success" : "default"}
                                            text={
                                                activeZone.stamp_image_url
                                                    ? "Đang dùng Landmark Stamp"
                                                    : "Đang dùng khối Nấc 1"
                                            }
                                        />
                                    </Space>
                                </Card>

                                {errorText && (
                                    <Alert
                                        type="error"
                                        showIcon
                                        closable
                                        onClose={() => setErrorText(null)}
                                        message={errorText}
                                    />
                                )}

                                <Tabs
                                    size="small"
                                    activeKey={activeTab}
                                    onChange={(k) => setActiveTab(k)}
                                    items={[
                                        {
                                            key: "ai",
                                            label: (
                                                <Space size={4}>
                                                    <ThunderboltOutlined />
                                                    <span>AI Vẽ Công trình (Provider Ngoài)</span>
                                                </Space>
                                            ),
                                            children: (
                                                <Space
                                                    direction="vertical"
                                                    size={10}
                                                    style={{ width: "100%" }}
                                                >
                                                    <Row gutter={[10, 10]}>
                                                        <Col xs={24} sm={12}>
                                                            <Text strong style={{ fontSize: 12 }}>
                                                                1. Chọn AI Provider (Đã cấu hình)
                                                            </Text>
                                                            <div
                                                                style={{
                                                                    display: "flex",
                                                                    gap: 6,
                                                                    marginTop: 4,
                                                                }}
                                                            >
                                                                <Select
                                                                    data-testid="stamp-provider-select"
                                                                    style={{ flex: 1 }}
                                                                    value={selectedConfigId}
                                                                    options={providerOptions}
                                                                    onChange={(val) => {
                                                                        setSelectedConfigId(val);
                                                                        setManualModelInput("");
                                                                        void loadModelsForProvider(val);
                                                                    }}
                                                                />
                                                                <Button
                                                                    icon={<ReloadOutlined />}
                                                                    loading={loadingModels}
                                                                    onClick={() =>
                                                                        void loadModelsForProvider(
                                                                            selectedConfigId
                                                                        )
                                                                    }
                                                                    title="Tải lại danh sách model từ /models"
                                                                />
                                                            </div>
                                                        </Col>
                                                        <Col xs={24} sm={12}>
                                                            <Space
                                                                style={{
                                                                    width: "100%",
                                                                    justifyContent: "space-between",
                                                                }}
                                                            >
                                                                <Text strong style={{ fontSize: 12 }}>
                                                                    2. Chọn Model (Raster PNG / SVG)
                                                                </Text>
                                                                {providerModels && (
                                                                    <Tag
                                                                        color={
                                                                            providerModels.live_fetched
                                                                                ? "green"
                                                                                : "orange"
                                                                        }
                                                                        style={{ fontSize: 10, margin: 0 }}
                                                                    >
                                                                        {providerModels.live_fetched
                                                                            ? `${providerModels.image_models.length} PNG · ${providerModels.llm_svg_models.length} SVG`
                                                                            : "Catalog dự phòng"}
                                                                    </Tag>
                                                                )}
                                                            </Space>
                                                            <Select
                                                                data-testid="stamp-model-select"
                                                                showSearch
                                                                loading={loadingModels}
                                                                style={{ width: "100%", marginTop: 4 }}
                                                                placeholder="Chọn model từ gateway..."
                                                                value={selectedModel || undefined}
                                                                onChange={(val) => {
                                                                    setSelectedModel(val);
                                                                    setManualModelInput("");
                                                                }}
                                                                options={[
                                                                    ...(providerModels?.image_models.length
                                                                        ? [
                                                                              {
                                                                                  label: "🎨 Sinh ảnh PNG nền trong suốt (Raster)",
                                                                                  options:
                                                                                      providerModels.image_models.map(
                                                                                          (m) => ({
                                                                                              label: m,
                                                                                              value: m,
                                                                                          })
                                                                                      ),
                                                                              },
                                                                          ]
                                                                        : []),
                                                                    ...(providerModels?.llm_svg_models
                                                                        .length
                                                                        ? [
                                                                              {
                                                                                  label: "✨ Suy luận vẽ Vector SVG 2:1 (gpt-6.1-terra / gpt-6.2-sol...)",
                                                                                  options:
                                                                                      providerModels.llm_svg_models.map(
                                                                                          (m) => ({
                                                                                              label: m,
                                                                                              value: m,
                                                                                          })
                                                                                      ),
                                                                              },
                                                                          ]
                                                                        : []),
                                                                ]}
                                                            />
                                                        </Col>
                                                    </Row>

                                                    <Row gutter={[10, 10]}>
                                                        <Col xs={24} sm={8}>
                                                            <Text type="secondary" style={{ fontSize: 11 }}>
                                                                Hoặc nhập Model ID tùy chỉnh:
                                                            </Text>
                                                            <Input
                                                                size="small"
                                                                placeholder="vd: gpt-image-2.6 hoặc gpt-6.1-terra"
                                                                value={manualModelInput}
                                                                onChange={(e) =>
                                                                    setManualModelInput(e.target.value)
                                                                }
                                                            />
                                                        </Col>
                                                        <Col xs={24} sm={8}>
                                                            <Text type="secondary" style={{ fontSize: 11 }}>
                                                                Chế độ xuất:
                                                            </Text>
                                                            <Select
                                                                size="small"
                                                                style={{ width: "100%" }}
                                                                value={generationMode}
                                                                onChange={(v) =>
                                                                    setGenerationMode(
                                                                        v as "auto" | "raster" | "svg"
                                                                    )
                                                                }
                                                                options={[
                                                                    {
                                                                        label: "Tự động theo model",
                                                                        value: "auto",
                                                                    },
                                                                    {
                                                                        label: "Ảnh PNG (/images/generations)",
                                                                        value: "raster",
                                                                    },
                                                                    {
                                                                        label: "Vector SVG 2:1 (LLM)",
                                                                        value: "svg",
                                                                    },
                                                                ]}
                                                            />
                                                        </Col>
                                                        <Col xs={24} sm={8}>
                                                            <Text type="secondary" style={{ fontSize: 11 }}>
                                                                Phong cách đồ họa:
                                                            </Text>
                                                            <Radio.Group
                                                                size="small"
                                                                value={artStyle}
                                                                onChange={(e) =>
                                                                    setArtStyle(
                                                                        e.target.value as
                                                                            | "simile_pixel"
                                                                            | "illustrated_25d"
                                                                    )
                                                                }
                                                                optionType="button"
                                                                options={[
                                                                    {
                                                                        label: "Simile Pixel",
                                                                        value: "simile_pixel",
                                                                    },
                                                                    {
                                                                        label: "2.5D Minh họa",
                                                                        value: "illustrated_25d",
                                                                    },
                                                                ]}
                                                            />
                                                        </Col>
                                                    </Row>

                                                    <div>
                                                        <Text strong style={{ fontSize: 12 }}>
                                                            3. Mô tả kiến trúc bổ sung (tùy chọn)
                                                        </Text>
                                                        <TextArea
                                                            rows={2}
                                                            style={{ marginTop: 4 }}
                                                            value={customPrompt}
                                                            onChange={(e) => setCustomPrompt(e.target.value)}
                                                            placeholder="VD: Mái kính xanh hiện đại, sảnh đón rộng có cây cảnh hai bên và bảng hiệu sảnh lễ tân..."
                                                        />
                                                    </div>

                                                    {/* Khối Ảnh chụp thực tế Landmark (Tùy chọn) */}
                                                    <Card
                                                        size="small"
                                                        data-testid="stamp-reference-box"
                                                        styles={{
                                                            body: {
                                                                padding: "8px 12px",
                                                                background: refPhotoUrl ? "#fdf4ff" : "#f8fafc",
                                                            },
                                                        }}
                                                    >
                                                        <Space
                                                            direction="vertical"
                                                            size={8}
                                                            style={{ width: "100%" }}
                                                        >
                                                            <Space
                                                                wrap
                                                                style={{
                                                                    width: "100%",
                                                                    justifyContent: "space-between",
                                                                }}
                                                            >
                                                                <Space size={6}>
                                                                    <CameraOutlined
                                                                        style={{ color: "#9333ea" }}
                                                                    />
                                                                    <Text strong style={{ fontSize: 12 }}>
                                                                        4. Ảnh chụp thực tế Landmark (Tùy chọn · Hỗ trợ dán Ctrl+V)
                                                                    </Text>
                                                                </Space>
                                                                <Space size={6}>
                                                                    <Upload
                                                                        accept=".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp"
                                                                        showUploadList={false}
                                                                        beforeUpload={
                                                                            handleBeforeUploadReference
                                                                        }
                                                                    >
                                                                        <Button
                                                                            size="small"
                                                                            icon={<UploadOutlined />}
                                                                            data-testid="stamp-reference-upload-btn"
                                                                        >
                                                                            {refPhotoUrl
                                                                                ? "Đổi ảnh thật"
                                                                                : "Chọn ảnh thực tế"}
                                                                        </Button>
                                                                    </Upload>
                                                                    {refPhotoUrl && (
                                                                        <Button
                                                                            size="small"
                                                                            danger
                                                                            icon={<DeleteOutlined />}
                                                                            onClick={() => {
                                                                                setRefPhotoUrl(null);
                                                                                setRefPhotoDims(null);
                                                                                setRefPhotoName("");
                                                                            }}
                                                                        >
                                                                            Gỡ ảnh
                                                                        </Button>
                                                                    )}
                                                                </Space>
                                                            </Space>

                                                            {refPhotoUrl && (
                                                                <Row gutter={[10, 8]} align="middle">
                                                                    <Col flex="88px">
                                                                        <div
                                                                            style={{
                                                                                width: 82,
                                                                                height: 62,
                                                                                borderRadius: 6,
                                                                                border: "1px solid #d8b4fe",
                                                                                overflow: "hidden",
                                                                                background: "#fff",
                                                                                display: "flex",
                                                                                alignItems: "center",
                                                                                justifyContent: "center",
                                                                            }}
                                                                        >
                                                                            <img
                                                                                data-testid="stamp-reference-thumb"
                                                                                src={refPhotoUrl}
                                                                                alt={refPhotoName || "Ảnh thực tế"}
                                                                                style={{
                                                                                    maxWidth: "100%",
                                                                                    maxHeight: "100%",
                                                                                    objectFit: "cover",
                                                                                }}
                                                                            />
                                                                        </div>
                                                                    </Col>
                                                                    <Col flex="1">
                                                                        <Space
                                                                            direction="vertical"
                                                                            size={6}
                                                                            style={{ width: "100%" }}
                                                                        >
                                                                            <Space wrap size={6}>
                                                                                <Text
                                                                                    type="secondary"
                                                                                    style={{ fontSize: 11 }}
                                                                                >
                                                                                    {refPhotoName || "Ảnh tham chiếu"}
                                                                                    {refPhotoDims
                                                                                        ? ` (${refPhotoDims.w}×${refPhotoDims.h}px)`
                                                                                        : ""}
                                                                                </Text>
                                                                                <Segmented
                                                                                    size="small"
                                                                                    data-testid="stamp-ref-fidelity-segmented"
                                                                                    value={refFidelity}
                                                                                    onChange={(v) =>
                                                                                        setRefFidelity(
                                                                                            v as
                                                                                                | "balanced"
                                                                                                | "strict"
                                                                                                | "creative"
                                                                                        )
                                                                                    }
                                                                                    options={[
                                                                                        {
                                                                                            label: "Cân bằng",
                                                                                            value: "balanced",
                                                                                        },
                                                                                        {
                                                                                            label: "Bám sát ảnh",
                                                                                            value: "strict",
                                                                                        },
                                                                                        {
                                                                                            label: "Cách điệu",
                                                                                            value: "creative",
                                                                                        },
                                                                                    ]}
                                                                                />
                                                                            </Space>
                                                                            <Button
                                                                                size="small"
                                                                                icon={<EyeOutlined />}
                                                                                loading={analyzingRef}
                                                                                data-testid="stamp-analyze-ref-btn"
                                                                                onClick={() =>
                                                                                    void handleAnalyzeReferencePhoto()
                                                                                }
                                                                            >
                                                                                AI phân tích ảnh → điền mô tả
                                                                            </Button>
                                                                        </Space>
                                                                    </Col>
                                                                </Row>
                                                            )}
                                                        </Space>
                                                    </Card>

                                                    <Space wrap>
                                                        <Button
                                                            type="primary"
                                                            data-testid="stamp-generate-btn"
                                                            icon={<ThunderboltOutlined />}
                                                            loading={generating}
                                                            onClick={() => void handleGeneratePreview()}
                                                        >
                                                            {generating
                                                                ? "Đang gọi AI vẽ Stamp..."
                                                                : refPhotoUrl
                                                                  ? `Dựng 2.5D từ ảnh thật (${effectiveModelToUse || "mặc định"})`
                                                                  : `Sinh bản xem trước (${effectiveModelToUse || "mặc định"})`}
                                                        </Button>
                                                        {preview && (
                                                            <>
                                                                <Button
                                                                    type="primary"
                                                                    style={{
                                                                        background: "#16a34a",
                                                                        borderColor: "#16a34a",
                                                                    }}
                                                                    data-testid="stamp-apply-preview-btn"
                                                                    icon={<CheckCircleOutlined />}
                                                                    loading={applying}
                                                                    onClick={() => void handleApplyAiPreview()}
                                                                >
                                                                    Áp dụng lên bản đồ
                                                                </Button>
                                                                <Button
                                                                    icon={<ReloadOutlined />}
                                                                    disabled={generating}
                                                                    onClick={() => void handleGeneratePreview()}
                                                                >
                                                                    Sinh lại
                                                                </Button>
                                                            </>
                                                        )}
                                                    </Space>

                                                    {preview && (
                                                        <Card
                                                            size="small"
                                                            title={
                                                                <Space wrap>
                                                                    <Tag color="purple">
                                                                        {preview.model_used}
                                                                    </Tag>
                                                                    <Tag color="blue">
                                                                        {preview.generation_mode}
                                                                    </Tag>
                                                                    {(() => {
                                                                        const sb = formatRefStrategyBadge(
                                                                            preview.reference_strategy_used
                                                                        );
                                                                        return sb ? (
                                                                            <Tag color={sb.color}>{sb.text}</Tag>
                                                                        ) : null;
                                                                    })()}
                                                                    <Text type="secondary" style={{ fontSize: 12 }}>
                                                                        {preview.width}×{preview.height}px
                                                                    </Text>
                                                                </Space>
                                                            }
                                                        >
                                                            <Row gutter={[12, 8]}>
                                                                {refPhotoUrl && (
                                                                    <Col xs={24} sm={10}>
                                                                        <Text
                                                                            type="secondary"
                                                                            style={{
                                                                                fontSize: 11,
                                                                                display: "block",
                                                                                marginBottom: 4,
                                                                            }}
                                                                        >
                                                                            Ảnh chụp thực tế đầu vào:
                                                                        </Text>
                                                                        <div
                                                                            style={{
                                                                                borderRadius: 8,
                                                                                border: "1px solid #cbd5e1",
                                                                                height: 200,
                                                                                background: "#f8fafc",
                                                                                display: "flex",
                                                                                alignItems: "center",
                                                                                justifyContent: "center",
                                                                                padding: 8,
                                                                                overflow: "hidden",
                                                                            }}
                                                                        >
                                                                            <img
                                                                                data-testid="stamp-preview-ref-compare"
                                                                                src={refPhotoUrl}
                                                                                alt="Ảnh chụp thực tế"
                                                                                style={{
                                                                                    maxWidth: "100%",
                                                                                    maxHeight: "100%",
                                                                                    objectFit: "contain",
                                                                                }}
                                                                            />
                                                                        </div>
                                                                    </Col>
                                                                )}
                                                                <Col xs={24} sm={refPhotoUrl ? 14 : 24}>
                                                                    {refPhotoUrl && (
                                                                        <Text
                                                                            type="secondary"
                                                                            style={{
                                                                                fontSize: 11,
                                                                                display: "block",
                                                                                marginBottom: 4,
                                                                            }}
                                                                        >
                                                                            Kết quả Isometric 2.5D nền trong suốt:
                                                                        </Text>
                                                                    )}
                                                                    <div
                                                                        style={{
                                                                            ...CHECKERBOARD_BG,
                                                                            borderRadius: 8,
                                                                            border: "1px dashed #cbd5e1",
                                                                            height: refPhotoUrl ? 200 : 220,
                                                                            display: "flex",
                                                                            alignItems: "center",
                                                                            justifyContent: "center",
                                                                            padding: 12,
                                                                        }}
                                                                    >
                                                                        <img
                                                                            data-testid="stamp-preview-image"
                                                                            src={preview.preview_data_url}
                                                                            alt="Preview Landmark Stamp"
                                                                            style={{
                                                                                maxWidth: "100%",
                                                                                maxHeight: "100%",
                                                                                objectFit: "contain",
                                                                            }}
                                                                        />
                                                                    </div>
                                                                </Col>
                                                            </Row>
                                                            {preview.vision_notes && (
                                                                <Alert
                                                                    type="info"
                                                                    showIcon
                                                                    style={{ marginTop: 8 }}
                                                                    message="Đặc tả Vision AI trích từ ảnh thực tế"
                                                                    description={preview.vision_notes}
                                                                />
                                                            )}
                                                            {preview.generation_mode.startsWith("ai_raster") && (
                                                                <div style={{ marginTop: 8 }}>
                                                                    <Checkbox
                                                                        checked={removeFlatBg}
                                                                        onChange={(e) =>
                                                                            setRemoveFlatBg(e.target.checked)
                                                                        }
                                                                    >
                                                                        Tự động tách nền trắng/phẳng &amp; cắt gọn viền thừa khi lưu
                                                                    </Checkbox>
                                                                </div>
                                                            )}
                                                        </Card>
                                                    )}

                                                    <Collapse
                                                        size="small"
                                                        items={[
                                                            {
                                                                key: "aistudio",
                                                                label: "Tùy chọn mở rộng: Nhờ Google AI Studio / Công cụ ảnh ngoài",
                                                                children: (
                                                                    <Space
                                                                        direction="vertical"
                                                                        size={8}
                                                                        style={{ width: "100%" }}
                                                                    >
                                                                        <Text type="secondary" style={{ fontSize: 12 }}>
                                                                            Bạn có thể dùng trực tiếp API Key Gemini trong Cấu hình LLM (cho các model Imagen / Gemini Image) hoặc copy Prompt chuẩn Isometric 2:1 bên dưới để chạy kèm ảnh thật trên Google AI Studio rồi dán (Ctrl+V) ảnh kết quả vào tab &quot;Tải ảnh PNG / WebP / SVG&quot;.
                                                                        </Text>
                                                                        <Space wrap>
                                                                            <Button
                                                                                size="small"
                                                                                icon={<CopyOutlined />}
                                                                                data-testid="stamp-copy-aistudio-prompt-btn"
                                                                                onClick={() =>
                                                                                    void handleCopyAiStudioPrompt()
                                                                                }
                                                                            >
                                                                                Copy Prompt Chuẩn 2:1 Isometric
                                                                            </Button>
                                                                            <Button
                                                                                size="small"
                                                                                icon={<LinkOutlined />}
                                                                                href="https://aistudio.google.com/"
                                                                                target="_blank"
                                                                                rel="noopener noreferrer"
                                                                            >
                                                                                Mở Google AI Studio
                                                                            </Button>
                                                                        </Space>
                                                                    </Space>
                                                                ),
                                                            },
                                                        ]}
                                                    />
                                                </Space>
                                            ),
                                        },
                                        {
                                            key: "presets",
                                            label: `Kho Mẫu Sẵn (${sortedPresets.length})`,
                                            children: (
                                                <Row gutter={[10, 10]}>
                                                    {sortedPresets.map((preset) => {
                                                        const recommended = preset.zone_types.includes(
                                                            activeZone.zone_type
                                                        );
                                                        return (
                                                            <Col key={preset.id} xs={12} sm={8}>
                                                                <Card
                                                                    size="small"
                                                                    styles={{ body: { padding: 10 } }}
                                                                    style={{
                                                                        borderColor: recommended
                                                                            ? "#818cf8"
                                                                            : undefined,
                                                                    }}
                                                                >
                                                                    <div
                                                                        style={{
                                                                            ...CHECKERBOARD_BG,
                                                                            height: 92,
                                                                            borderRadius: 6,
                                                                            display: "flex",
                                                                            alignItems: "center",
                                                                            justifyContent: "center",
                                                                            marginBottom: 8,
                                                                        }}
                                                                    >
                                                                        <img
                                                                            src={preset.preview_svg_data_url}
                                                                            alt={preset.label}
                                                                            style={{
                                                                                maxWidth: "88%",
                                                                                maxHeight: "88%",
                                                                            }}
                                                                        />
                                                                    </div>
                                                                    <Text
                                                                        strong
                                                                        ellipsis
                                                                        style={{
                                                                            display: "block",
                                                                            fontSize: 12,
                                                                        }}
                                                                    >
                                                                        {preset.label}
                                                                    </Text>
                                                                    <Text
                                                                        type="secondary"
                                                                        style={{
                                                                            display: "block",
                                                                            fontSize: 11,
                                                                            minHeight: 32,
                                                                            marginBottom: 6,
                                                                        }}
                                                                    >
                                                                        {preset.description}
                                                                    </Text>
                                                                    <Space
                                                                        style={{
                                                                            width: "100%",
                                                                            justifyContent: "space-between",
                                                                        }}
                                                                    >
                                                                        {recommended ? (
                                                                            <Tag
                                                                                color="blue"
                                                                                style={{
                                                                                    margin: 0,
                                                                                    fontSize: 10,
                                                                                }}
                                                                            >
                                                                                Khuyên dùng
                                                                            </Tag>
                                                                        ) : (
                                                                            <span />
                                                                        )}
                                                                        <Button
                                                                            size="small"
                                                                            type="primary"
                                                                            data-testid={`stamp-preset-apply-${preset.id}`}
                                                                            loading={applying}
                                                                            onClick={() =>
                                                                                void handleApplyPreset(
                                                                                    preset
                                                                                )
                                                                            }
                                                                        >
                                                                            Áp dụng
                                                                        </Button>
                                                                    </Space>
                                                                </Card>
                                                            </Col>
                                                        );
                                                    })}
                                                </Row>
                                            ),
                                        },
                                        {
                                            key: "upload",
                                            label: (
                                                <Space size={4}>
                                                    <UploadOutlined />
                                                    <span>Tải ảnh PNG / WebP / SVG</span>
                                                </Space>
                                            ),
                                            children: (
                                                <Space
                                                    direction="vertical"
                                                    size={10}
                                                    style={{ width: "100%" }}
                                                >
                                                    <Upload.Dragger
                                                        accept=".png,.webp,.svg,image/png,image/webp,image/svg+xml"
                                                        showUploadList={false}
                                                        beforeUpload={handleBeforeUploadFile}
                                                    >
                                                        <p className="ant-upload-drag-icon">
                                                            <InboxOutlined />
                                                        </p>
                                                        <p className="ant-upload-text">
                                                            Kéo thả hoặc bấm để chọn tệp PNG, WebP hoặc SVG nền trong suốt (≤ 5MB)
                                                        </p>
                                                    </Upload.Dragger>
                                                    {uploadPreviewUrl && (
                                                        <Card size="small" title={uploadFileName}>
                                                            <div
                                                                style={{
                                                                    ...CHECKERBOARD_BG,
                                                                    height: 160,
                                                                    display: "flex",
                                                                    alignItems: "center",
                                                                    justifyContent: "center",
                                                                    borderRadius: 6,
                                                                    marginBottom: 8,
                                                                }}
                                                            >
                                                                <img
                                                                    src={uploadPreviewUrl}
                                                                    alt={uploadFileName}
                                                                    style={{
                                                                        maxWidth: "90%",
                                                                        maxHeight: "90%",
                                                                        objectFit: "contain",
                                                                    }}
                                                                />
                                                            </div>
                                                            <Space
                                                                wrap
                                                                style={{
                                                                    width: "100%",
                                                                    justifyContent: "space-between",
                                                                }}
                                                            >
                                                                <Checkbox
                                                                    checked={uploadCleanBg}
                                                                    onChange={(e) =>
                                                                        setUploadCleanBg(e.target.checked)
                                                                    }
                                                                >
                                                                    Tự động tách nền phẳng &amp; cắt gọn viền
                                                                </Checkbox>
                                                                <Button
                                                                    type="primary"
                                                                    loading={applying}
                                                                    onClick={() => void handleConfirmUpload()}
                                                                >
                                                                    Lưu lên Khu vực này
                                                                </Button>
                                                            </Space>
                                                        </Card>
                                                    )}
                                                </Space>
                                            ),
                                        },
                                        {
                                            key: "model3d",
                                            label: (
                                                <span data-testid="studio-tab-model3d">
                                                    <SlidersOutlined /> Mô hình 3D (LLM / .glb)
                                                </span>
                                            ),
                                            children: (
                                                <Space direction="vertical" size={12} style={{ width: "100%" }}>
                                                    {/* 1. Sinh Bản vẽ 3D bằng LLM */}
                                                    <Card
                                                        size="small"
                                                        title="1. Sinh Bản vẽ Kiến trúc 3D bằng LLM (Cloud hoặc Local)"
                                                        styles={{ body: { padding: 12 } }}
                                                    >
                                                        <Space direction="vertical" size={8} style={{ width: "100%" }}>
                                                            <Row gutter={[8, 8]}>
                                                                <Col xs={24} sm={12}>
                                                                    <Text type="secondary" style={{ fontSize: 11 }}>
                                                                        AI Provider (dùng chung Cloud / Ollama / vLLM)
                                                                    </Text>
                                                                    <Select
                                                                        size="small"
                                                                        style={{ width: "100%", marginTop: 4 }}
                                                                        value={selectedConfigId}
                                                                        options={providerOptions}
                                                                        onChange={(val) => {
                                                                            setSelectedConfigId(val);
                                                                            void loadModelsForProvider(val);
                                                                        }}
                                                                    />
                                                                </Col>
                                                                <Col xs={24} sm={12}>
                                                                    <Text type="secondary" style={{ fontSize: 11 }}>
                                                                        Model LLM suy luận 3D (hoặc nhập tay tên model Local)
                                                                    </Text>
                                                                    <Space.Compact style={{ width: "100%", marginTop: 4 }}>
                                                                        <Select
                                                                            size="small"
                                                                            loading={loadingModels}
                                                                            style={{ width: "55%" }}
                                                                            value={selectedModel || undefined}
                                                                            placeholder="Chọn model"
                                                                            options={(providerModels?.llm_svg_models || []).map((m) => ({
                                                                                label: m,
                                                                                value: m,
                                                                            }))}
                                                                            onChange={(m) => {
                                                                                setSelectedModel(m);
                                                                                setManualModelInput("");
                                                                            }}
                                                                        />
                                                                        <Input
                                                                            size="small"
                                                                            style={{ width: "45%" }}
                                                                            placeholder="Hoặc gõ model..."
                                                                            value={manualModelInput}
                                                                            onChange={(e) => setManualModelInput(e.target.value)}
                                                                        />
                                                                    </Space.Compact>
                                                                </Col>
                                                            </Row>

                                                            <TextArea
                                                                rows={2}
                                                                value={prompt3d}
                                                                onChange={(e) => setPrompt3d(e.target.value)}
                                                                placeholder={`Mô tả thêm kiến trúc 3D cho "${activeZone.name}" (VD: tháp 18 tầng kính xanh, khối đế 2 tầng, mái vườn xanh có pergola...)`}
                                                            />

                                                            <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                                                                <Checkbox
                                                                    checked={useExistingStampRef}
                                                                    disabled={!activeZone.stamp_image_url && !refPhotoUrl}
                                                                    onChange={(e) => setUseExistingStampRef(e.target.checked)}
                                                                >
                                                                    Dùng kèm ảnh chụp / ảnh Stamp góc 0° đang có (Vision)
                                                                </Checkbox>
                                                                <Button
                                                                    type="primary"
                                                                    data-testid="model3d-generate-btn"
                                                                    icon={<ThunderboltOutlined />}
                                                                    loading={generating3d}
                                                                    onClick={() => void handleGenerate3DBlueprint()}
                                                                >
                                                                    {generating3d
                                                                        ? "Đang suy luận JSON 3D..."
                                                                        : "Sinh Bản vẽ 3D bằng LLM"}
                                                                </Button>
                                                            </Space>
                                                            {model3dLastNote && (
                                                                <Alert type="info" showIcon message={model3dLastNote} />
                                                            )}
                                                        </Space>
                                                    </Card>

                                                    {/* 2. Xem trước 3D xoay 360° & Tinh chỉnh thông số */}
                                                    <Card
                                                        size="small"
                                                        title="2. Xem trước 3D Xoay 360° & Tinh chỉnh thông số (0 token)"
                                                        extra={
                                                            <Button
                                                                type="primary"
                                                                size="small"
                                                                data-testid="model3d-apply-btn"
                                                                icon={<CheckCircleOutlined />}
                                                                loading={saving3d}
                                                                onClick={() => void handleApply3DSpec()}
                                                            >
                                                                Áp dụng Bản vẽ 3D
                                                            </Button>
                                                        }
                                                        styles={{ body: { padding: 12 } }}
                                                    >
                                                        <Row gutter={[12, 12]}>
                                                            <Col xs={24} md={13}>
                                                                {activeTab === "model3d" && (
                                                                    <React.Suspense
                                                                        fallback={
                                                                            <div style={{ height: 245, display: "flex", alignItems: "center", justifyContent: "center", background: "#f1f5f9", borderRadius: 10 }}>
                                                                                <Spin tip="Đang tải khung 3D..." />
                                                                            </div>
                                                                        }
                                                                    >
                                                                        <MiniBuilding3DPreview
                                                                            spec={specDraft}
                                                                            glbUrl={
                                                                                activeZone.model_3d_source === "glb_upload"
                                                                                    ? activeZone.model_3d_glb_url
                                                                                    : null
                                                                            }
                                                                            zoneType={activeZone.zone_type}
                                                                            zoneName={activeZone.name}
                                                                            height={245}
                                                                        />
                                                                    </React.Suspense>
                                                                )}
                                                            </Col>
                                                            <Col xs={24} md={11}>
                                                                <Space direction="vertical" size={8} style={{ width: "100%" }}>
                                                                    <div>
                                                                        <Text style={{ fontSize: 12 }}>
                                                                            Số tầng tháp: <strong>{specDraft.tower.floors}</strong>
                                                                        </Text>
                                                                        <Slider
                                                                            min={1}
                                                                            max={35}
                                                                            value={specDraft.tower.floors}
                                                                            onChange={(val) =>
                                                                                setSpecDraft((prev) => ({
                                                                                    ...prev,
                                                                                    tower: { ...prev.tower, floors: val },
                                                                                }))
                                                                            }
                                                                        />
                                                                    </div>
                                                                    <Row gutter={8}>
                                                                        <Col span={12}>
                                                                            <Text style={{ fontSize: 11 }}>Kiểu mái</Text>
                                                                            <Select
                                                                                size="small"
                                                                                style={{ width: "100%", marginTop: 2 }}
                                                                                value={specDraft.roof.style as Model3DRoofStyle}
                                                                                options={[
                                                                                    { label: "Mái bằng", value: "flat_parapet" },
                                                                                    { label: "Mái Nhật", value: "hip_tile" },
                                                                                    { label: "Mái Thái", value: "gable_tile" },
                                                                                    { label: "Mái dốc kim loại", value: "sloped_metal" },
                                                                                    { label: "Vòm kính", value: "glass_skylight" },
                                                                                    { label: "Sân vườn mái", value: "garden_terrace" },
                                                                                ]}
                                                                                onChange={(val) =>
                                                                                    setSpecDraft((prev) => ({
                                                                                        ...prev,
                                                                                        roof: { ...prev.roof, style: val },
                                                                                    }))
                                                                                }
                                                                            />
                                                                        </Col>
                                                                        <Col span={12}>
                                                                            <Text style={{ fontSize: 11 }}>Kiểu kính</Text>
                                                                            <Select
                                                                                size="small"
                                                                                style={{ width: "100%", marginTop: 2 }}
                                                                                value={specDraft.facade.window_style as Model3DWindowStyle}
                                                                                options={[
                                                                                    { label: "Ô cửa xanh", value: "punched_blue" },
                                                                                    { label: "Vách kính lớn", value: "curtain_glass" },
                                                                                    { label: "Băng ngang", value: "ribbon_horizontal" },
                                                                                    { label: "Ánh đèn ấm", value: "warm_residential" },
                                                                                ]}
                                                                                onChange={(val) =>
                                                                                    setSpecDraft((prev) => ({
                                                                                        ...prev,
                                                                                        facade: { ...prev.facade, window_style: val },
                                                                                    }))
                                                                                }
                                                                            />
                                                                        </Col>
                                                                    </Row>
                                                                    <div>
                                                                        <Text style={{ fontSize: 11 }}>
                                                                            Số cột cửa sổ: <strong>{specDraft.facade.window_cols}</strong>
                                                                        </Text>
                                                                        <Slider
                                                                            min={1}
                                                                            max={12}
                                                                            value={specDraft.facade.window_cols}
                                                                            onChange={(val) =>
                                                                                setSpecDraft((prev) => ({
                                                                                    ...prev,
                                                                                    facade: { ...prev.facade, window_cols: val },
                                                                                }))
                                                                            }
                                                                        />
                                                                    </div>
                                                                    <Space wrap size={10}>
                                                                        <label style={{ fontSize: 11, display: "flex", alignItems: "center", gap: 4 }}>
                                                                            Thân
                                                                            <input
                                                                                type="color"
                                                                                value={specDraft.tower.body_color}
                                                                                onChange={(e) => {
                                                                                    const c = e.target.value;
                                                                                    setSpecDraft((prev) => ({
                                                                                        ...prev,
                                                                                        tower: { ...prev.tower, body_color: c },
                                                                                    }));
                                                                                }}
                                                                            />
                                                                        </label>
                                                                        <label style={{ fontSize: 11, display: "flex", alignItems: "center", gap: 4 }}>
                                                                            Viền
                                                                            <input
                                                                                type="color"
                                                                                value={specDraft.tower.trim_color}
                                                                                onChange={(e) => {
                                                                                    const c = e.target.value;
                                                                                    setSpecDraft((prev) => ({
                                                                                        ...prev,
                                                                                        tower: { ...prev.tower, trim_color: c },
                                                                                    }));
                                                                                }}
                                                                            />
                                                                        </label>
                                                                        <label style={{ fontSize: 11, display: "flex", alignItems: "center", gap: 4 }}>
                                                                            Mái
                                                                            <input
                                                                                type="color"
                                                                                value={specDraft.roof.color}
                                                                                onChange={(e) => {
                                                                                    const c = e.target.value;
                                                                                    setSpecDraft((prev) => ({
                                                                                        ...prev,
                                                                                        roof: { ...prev.roof, color: c },
                                                                                    }));
                                                                                }}
                                                                            />
                                                                        </label>
                                                                    </Space>
                                                                    <Space wrap size={12}>
                                                                        <Space size={4}>
                                                                            <Switch
                                                                                size="small"
                                                                                checked={specDraft.podium.enabled}
                                                                                onChange={(chk) =>
                                                                                    setSpecDraft((prev) => ({
                                                                                        ...prev,
                                                                                        podium: { ...prev.podium, enabled: chk },
                                                                                    }))
                                                                                }
                                                                            />
                                                                            <Text style={{ fontSize: 11 }}>Khối đế</Text>
                                                                        </Space>
                                                                        <Space size={4}>
                                                                            <Switch
                                                                                size="small"
                                                                                checked={specDraft.facade.balconies.enabled}
                                                                                onChange={(chk) =>
                                                                                    setSpecDraft((prev) => ({
                                                                                        ...prev,
                                                                                        facade: {
                                                                                            ...prev.facade,
                                                                                            balconies: { ...prev.facade.balconies, enabled: chk },
                                                                                        },
                                                                                    }))
                                                                                }
                                                                            />
                                                                            <Text style={{ fontSize: 11 }}>Ban công</Text>
                                                                        </Space>
                                                                    </Space>
                                                                </Space>
                                                            </Col>
                                                        </Row>
                                                    </Card>

                                                    {/* 3. 6 Mẫu 3D dựng sẵn & Billboard */}
                                                    <Card
                                                        size="small"
                                                        title="3. Kho Mẫu Kiến trúc 3D dựng sẵn & Smart 4-View Stamp"
                                                        extra={
                                                            <Button
                                                                size="small"
                                                                data-testid="model3d-billboard-btn"
                                                                disabled={!activeZone.stamp_image_url}
                                                                loading={saving3d}
                                                                onClick={() => void handleUseBillboard3D()}
                                                            >
                                                                Dùng 4 góc Stamp (Billboard 3D)
                                                            </Button>
                                                        }
                                                        styles={{ body: { padding: 10 } }}
                                                    >
                                                        <Row gutter={[8, 8]}>
                                                            {(catalog?.presets_3d || []).map((p3) => (
                                                                <Col xs={12} sm={8} key={p3.id}>
                                                                    <Button
                                                                        block
                                                                        size="small"
                                                                        style={{ height: "auto", padding: "6px 8px", textAlign: "left", whiteSpace: "normal" }}
                                                                        loading={saving3d}
                                                                        onClick={() => void handleApply3DPreset(p3)}
                                                                    >
                                                                        <div style={{ fontWeight: 600, fontSize: 12 }}>{p3.label}</div>
                                                                        <div style={{ fontSize: 10, color: "#64748b" }}>{p3.description}</div>
                                                                    </Button>
                                                                </Col>
                                                            ))}
                                                        </Row>
                                                    </Card>

                                                    {/* 4. Upload .glb tùy chọn & Gỡ */}
                                                    <Card size="small" styles={{ body: { padding: 10 } }}>
                                                        <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                                                            <Upload
                                                                accept=".glb"
                                                                showUploadList={false}
                                                                beforeUpload={(file) => {
                                                                    void handleUpload3DGlb(file);
                                                                    return false;
                                                                }}
                                                            >
                                                                <Button
                                                                    size="small"
                                                                    icon={<UploadOutlined />}
                                                                    loading={uploadingGlb}
                                                                >
                                                                    Tải tệp .glb tự chọn (≤ 15MB)
                                                                </Button>
                                                            </Upload>
                                                            {activeZone.model_3d_source && (
                                                                <Popconfirm
                                                                    title="Gỡ mô hình 3D tùy chỉnh của khu vực này?"
                                                                    onConfirm={() => void handleDelete3DModel()}
                                                                >
                                                                    <Button
                                                                        danger
                                                                        size="small"
                                                                        icon={<DeleteOutlined />}
                                                                        loading={saving3d}
                                                                    >
                                                                        Gỡ cấu hình 3D
                                                                    </Button>
                                                                </Popconfirm>
                                                            )}
                                                        </Space>
                                                    </Card>
                                                </Space>
                                            ),
                                        },
                                    ]}
                                />

                                {/* Bộ 4 góc xoay Isometric (0° / 90° / 180° / 270°) */}
                                {activeZone.stamp_image_url && (
                                    <Card
                                        size="small"
                                        data-testid="stamp-4-angles-card"
                                        title={
                                            <Space size={6}>
                                                <RotateRightOutlined style={{ color: "#4f46e5" }} />
                                                <span>Bộ 4 góc xoay Isometric (0° · 90° · 180° · 270°)</span>
                                            </Space>
                                        }
                                        extra={
                                            <Button
                                                size="small"
                                                type="primary"
                                                data-testid="stamp-generate-4-angles-btn"
                                                icon={<ThunderboltOutlined />}
                                                loading={generating4Angles}
                                                onClick={() => void handleGenerate4Angles()}
                                            >
                                                {generating4Angles
                                                    ? "Đang sinh 3 góc..."
                                                    : `Sinh đủ 4 góc (${effectiveModelToUse || "AI"})`}
                                            </Button>
                                        }
                                        styles={{ body: { padding: "10px 14px" } }}
                                    >
                                        <Row gutter={[10, 8]}>
                                            {([
                                                { angle: 0 as const, label: "ĐN 0° (Chính)" },
                                                { angle: 90 as const, label: "TN 90°" },
                                                { angle: 180 as const, label: "TB 180° (Sau)" },
                                                { angle: 270 as const, label: "ĐB 270°" },
                                            ]).map((slot) => {
                                                const angleUrl =
                                                    slot.angle === 0
                                                        ? activeZone.stamp_angle_urls?.["0"] ||
                                                          activeZone.stamp_image_url ||
                                                          ""
                                                        : activeZone.stamp_angle_urls?.[String(slot.angle)] || "";
                                                return (
                                                    <Col key={slot.angle} xs={12} sm={6}>
                                                        <div
                                                            data-testid={`stamp-angle-slot-${slot.angle}`}
                                                            style={{
                                                                border: angleUrl
                                                                    ? "1px solid #a5b4fc"
                                                                    : "1px dashed #cbd5e1",
                                                                borderRadius: 8,
                                                                padding: 6,
                                                                background: angleUrl ? "#ffffff" : "#f8fafc",
                                                                textAlign: "center",
                                                            }}
                                                        >
                                                            <Text
                                                                strong
                                                                style={{
                                                                    fontSize: 11,
                                                                    display: "block",
                                                                    marginBottom: 4,
                                                                }}
                                                            >
                                                                {slot.label}
                                                            </Text>
                                                            <div
                                                                style={{
                                                                    display: "flex",
                                                                    justifyContent: "center",
                                                                    marginBottom: 4,
                                                                }}
                                                            >
                                                                {angleUrl ? (
                                                                    <StampAuthThumb
                                                                        src={angleUrl}
                                                                        alt={slot.label}
                                                                        size={64}
                                                                    />
                                                                ) : (
                                                                    <div
                                                                        style={{
                                                                            width: 64,
                                                                            height: 64,
                                                                            borderRadius: 6,
                                                                            border: "1px dashed #cbd5e1",
                                                                            display: "flex",
                                                                            alignItems: "center",
                                                                            justifyContent: "center",
                                                                            fontSize: 10,
                                                                            color: "#94a3b8",
                                                                            padding: 4,
                                                                        }}
                                                                    >
                                                                        Dùng 0°
                                                                    </div>
                                                                )}
                                                            </div>
                                                            {slot.angle !== 0 ? (
                                                                <Upload
                                                                    accept=".png,.webp,.svg,image/png,image/webp,image/svg+xml"
                                                                    showUploadList={false}
                                                                    beforeUpload={(file) =>
                                                                        handleUploadSingleAngle(
                                                                            slot.angle as 90 | 180 | 270,
                                                                            file
                                                                        )
                                                                    }
                                                                >
                                                                    <Button
                                                                        size="small"
                                                                        type="link"
                                                                        loading={uploadingAngle === slot.angle}
                                                                        style={{ padding: 0, height: 20, fontSize: 11 }}
                                                                    >
                                                                        Tải riêng góc {slot.angle}°
                                                                    </Button>
                                                                </Upload>
                                                            ) : (
                                                                <Tag
                                                                    color="blue"
                                                                    style={{ margin: 0, fontSize: 10 }}
                                                                >
                                                                    Ảnh gốc 0°
                                                                </Tag>
                                                            )}
                                                        </div>
                                                    </Col>
                                                );
                                            })}
                                        </Row>
                                    </Card>
                                )}

                                {/* Footer tinh chỉnh kích thước / điểm neo / hoàn về mặc định */}
                                {activeZone.stamp_image_url && (
                                    <Card
                                        size="small"
                                        title={
                                            <Space size={6}>
                                                <SlidersOutlined />
                                                <span>Tinh chỉnh Tỷ lệ &amp; Điểm neo chân đế</span>
                                            </Space>
                                        }
                                        styles={{ body: { padding: "10px 14px" } }}
                                    >
                                        <Row gutter={[16, 8]} align="middle">
                                            <Col xs={24} sm={9}>
                                                <Text style={{ fontSize: 12 }}>
                                                    Tỷ lệ công trình: <strong>{scaleVal.toFixed(2)}x</strong>
                                                </Text>
                                                <Slider
                                                    min={0.5}
                                                    max={2.0}
                                                    step={0.05}
                                                    value={scaleVal}
                                                    onChange={(v) => setScaleVal(v)}
                                                />
                                            </Col>
                                            <Col xs={24} sm={9}>
                                                <Text style={{ fontSize: 12 }}>
                                                    Độ bám chân đế (Anchor Y):{" "}
                                                    <strong>{anchorYVal.toFixed(2)}</strong>
                                                </Text>
                                                <Slider
                                                    min={0.6}
                                                    max={0.98}
                                                    step={0.01}
                                                    value={anchorYVal}
                                                    onChange={(v) => setAnchorYVal(v)}
                                                />
                                            </Col>
                                            <Col xs={24} sm={6} style={{ textAlign: "right" }}>
                                                <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                                    <Button
                                                        block
                                                        size="small"
                                                        type="primary"
                                                        icon={<SaveOutlined />}
                                                        loading={savingTransform}
                                                        onClick={() => void handleSaveTransform()}
                                                    >
                                                        Lưu căn chỉnh
                                                    </Button>
                                                    <Popconfirm
                                                        title={`Hoàn "${activeZone.name}" về khối 2.5D Nấc 1?`}
                                                        okText="Hoàn về mặc định"
                                                        cancelText="Hủy"
                                                        onConfirm={() => void handleRevertToDefault()}
                                                    >
                                                        <Button
                                                            block
                                                            size="small"
                                                            danger
                                                            data-testid="stamp-revert-btn"
                                                            icon={<RollbackOutlined />}
                                                            loading={savingTransform}
                                                        >
                                                            Hoàn về mặc định
                                                        </Button>
                                                    </Popconfirm>
                                                </Space>
                                            </Col>
                                        </Row>
                                    </Card>
                                )}
                            </Space>
                        )}
                    </Col>
                </Row>
            )}
        </Modal>
    );
};
