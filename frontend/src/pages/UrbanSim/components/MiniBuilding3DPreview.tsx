import { BulbOutlined } from "@ant-design/icons";
import { Alert, Button, Tag } from "antd";
import React, { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { ParametricBuilding3DSpec } from "../../../services/urbanSimApi";
import {
    buildParametricBuildingGroup,
    disposeThreeObject,
    loadGlbBuildingGroup,
    normalizeClient3DSpec,
} from "../utils/threeDioramaBuilder";

export interface MiniBuilding3DPreviewProps {
    spec?: ParametricBuilding3DSpec | null;
    glbUrl?: string | null;
    zoneType?: string | null;
    zoneName?: string;
    height?: number;
}

function detectWebGLSupported(): boolean {
    try {
        const c = document.createElement("canvas");
        return Boolean(window.WebGLRenderingContext && (c.getContext("webgl2") || c.getContext("webgl")));
    } catch {
        return false;
    }
}

export const MiniBuilding3DPreview: React.FC<MiniBuilding3DPreviewProps> = ({
    spec,
    glbUrl,
    zoneType,
    zoneName,
    height = 250,
}) => {
    const containerRef = useRef<HTMLDivElement | null>(null);
    const [webglOk] = useState<boolean>(() => detectWebGLSupported());
    const [webglLost, setWebglLost] = useState<boolean>(false);
    const [isNight, setIsNight] = useState<boolean>(false);
    const [glbError, setGlbError] = useState<string | null>(null);

    const normalizedSpec = useMemo(
        () => normalizeClient3DSpec(spec, zoneType),
        [spec, zoneType]
    );

    useEffect(() => {
        const host = containerRef.current;
        if (!host || !webglOk || webglLost) return;

        let cancelled = false;
        const abortCtrl = new AbortController();
        const width = Math.max(240, host.clientWidth || 340);
        const h = Math.max(180, height);

        const scene = new THREE.Scene();
        scene.background = new THREE.Color(isNight ? "#0f172a" : "#e2f1ff");

        const camera = new THREE.PerspectiveCamera(40, width / h, 0.2, 300);
        const renderer = new THREE.WebGLRenderer({
            antialias: true,
            alpha: false,
            preserveDrawingBuffer: true,
        });
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
        renderer.setSize(width, h);
        renderer.shadowMap.enabled = true;
        renderer.shadowMap.type = THREE.PCFSoftShadowMap;
        renderer.outputColorSpace = THREE.SRGBColorSpace;

        const domEl = renderer.domElement;
        domEl.style.display = "block";
        domEl.style.width = "100%";
        domEl.style.height = "100%";
        host.replaceChildren(domEl);

        const onContextLost = (e: Event) => {
            e.preventDefault();
            setWebglLost(true);
        };
        domEl.addEventListener("webglcontextlost", onContextLost);

        const controls = new OrbitControls(camera, domEl);
        controls.enableDamping = true;
        controls.dampingFactor = 0.08;
        controls.autoRotate = true;
        controls.autoRotateSpeed = 1.1;
        controls.minPolarAngle = 0.25;
        controls.maxPolarAngle = Math.PI / 2 - 0.05;

        const stopAutoRotate = () => {
            controls.autoRotate = false;
        };
        domEl.addEventListener("pointerdown", stopAutoRotate);

        // Lighting
        const hemi = new THREE.HemisphereLight(
            isNight ? "#64748b" : "#f8fafc",
            isNight ? "#0f172a" : "#64748b",
            isNight ? 0.55 : 1.05
        );
        const dir = new THREE.DirectionalLight(isNight ? "#93c5fd" : "#fffbeb", isNight ? 0.6 : 1.35);
        dir.position.set(16, 28, 18);
        dir.castShadow = true;
        dir.shadow.mapSize.set(1024, 1024);
        scene.add(hemi, dir);

        // Base plinth pad
        const plinth = new THREE.Mesh(
            new THREE.CylinderGeometry(9.5, 10.2, 0.7, 24),
            new THREE.MeshStandardMaterial({ color: isNight ? "#1e293b" : "#cbd5e1", roughness: 0.85 })
        );
        plinth.position.y = -0.35;
        plinth.receiveShadow = true;
        scene.add(plinth);

        const buildingHolder = new THREE.Group();
        scene.add(buildingHolder);

        const frameCameraToHolder = () => {
            const box = new THREE.Box3().setFromObject(buildingHolder);
            const size = new THREE.Vector3();
            const center = new THREE.Vector3();
            box.getSize(size);
            box.getCenter(center);
            if (size.lengthSq() < 0.01) {
                center.set(0, 4, 0);
                size.set(8, 8, 8);
            }
            const maxDim = Math.max(size.x, size.y, size.z, 8);
            const dist = maxDim * 1.85;
            controls.target.copy(center);
            camera.position.set(center.x + dist * 0.72, center.y + dist * 0.45, center.z + dist * 0.85);
            controls.update();
        };

        if (glbUrl) {
            loadGlbBuildingGroup(glbUrl, 13, 11, abortCtrl.signal)
                .then((glbGroup) => {
                    if (cancelled) {
                        disposeThreeObject(glbGroup);
                        return;
                    }
                    setGlbError(null);
                    buildingHolder.add(glbGroup);
                    frameCameraToHolder();
                })
                .catch((err) => {
                    if (cancelled || abortCtrl.signal.aborted) return;
                    setGlbError(err instanceof Error ? err.message : "Không thể nạp file .glb");
                    const fallback = buildParametricBuildingGroup(normalizedSpec, 13, 11, { isNight });
                    buildingHolder.add(fallback);
                    frameCameraToHolder();
                });
        } else {
            const bGroup = buildParametricBuildingGroup(normalizedSpec, 13, 11, { isNight });
            buildingHolder.add(bGroup);
            frameCameraToHolder();
        }

        const ro = new ResizeObserver(() => {
            if (!containerRef.current) return;
            const nw = Math.max(200, containerRef.current.clientWidth || width);
            camera.aspect = nw / h;
            camera.updateProjectionMatrix();
            renderer.setSize(nw, h);
        });
        ro.observe(host);

        let raf = 0;
        const animate = () => {
            if (cancelled) return;
            raf = window.requestAnimationFrame(animate);
            controls.update();
            renderer.render(scene, camera);
        };
        raf = window.requestAnimationFrame(animate);

        return () => {
            cancelled = true;
            abortCtrl.abort();
            window.cancelAnimationFrame(raf);
            ro.disconnect();
            domEl.removeEventListener("webglcontextlost", onContextLost);
            domEl.removeEventListener("pointerdown", stopAutoRotate);
            controls.dispose();
            disposeThreeObject(scene);
            renderer.dispose();
            if (domEl.parentNode === host) {
                host.removeChild(domEl);
            }
        };
    }, [normalizedSpec, glbUrl, isNight, height, webglOk, webglLost]);

    if (!webglOk || webglLost) {
        return (
            <Alert
                type="warning"
                showIcon
                message="Trình duyệt chưa sẵn sàng WebGL"
                description="Không thể khởi tạo khung xem trước 3D WebGL. Bạn vẫn có thể lưu thông số hoặc dùng 2.5D Isometric."
            />
        );
    }

    return (
        <div
            data-testid="mini-building-3d-preview"
            style={{
                position: "relative",
                width: "100%",
                height,
                borderRadius: 10,
                overflow: "hidden",
                border: "1px solid #cbd5e1",
                background: isNight ? "#0f172a" : "#e2f1ff",
            }}
        >
            <div ref={containerRef} style={{ width: "100%", height: "100%" }} />
            <div
                style={{
                    position: "absolute",
                    top: 8,
                    left: 10,
                    display: "flex",
                    gap: 6,
                    alignItems: "center",
                    pointerEvents: "none",
                }}
            >
                <Tag color={glbUrl ? "purple" : "blue"} style={{ margin: 0 }}>
                    {glbUrl ? "Mô hình .glb" : `${normalizedSpec.tower.floors} tầng · ${normalizedSpec.roof.style}`}
                </Tag>
                {zoneName && (
                    <Tag style={{ margin: 0, background: "rgba(255,255,255,0.88)" }}>
                        {zoneName}
                    </Tag>
                )}
            </div>
            <div style={{ position: "absolute", top: 8, right: 8, display: "flex", gap: 6 }}>
                <Button
                    size="small"
                    data-testid="mini-3d-daynight-toggle"
                    icon={<BulbOutlined />}
                    onClick={() => setIsNight((prev) => !prev)}
                >
                    {isNight ? "Ban đêm" : "Ban ngày"}
                </Button>
            </div>
            {glbError && (
                <div
                    style={{
                        position: "absolute",
                        bottom: 8,
                        left: 8,
                        right: 8,
                        background: "rgba(254, 243, 199, 0.94)",
                        color: "#92400e",
                        fontSize: 11,
                        padding: "4px 8px",
                        borderRadius: 6,
                    }}
                >
                    {glbError}
                </div>
            )}
            <div
                style={{
                    position: "absolute",
                    bottom: 6,
                    right: 10,
                    fontSize: 11,
                    color: isNight ? "#cbd5e1" : "#334155",
                    background: isNight ? "rgba(15,23,42,0.65)" : "rgba(255,255,255,0.75)",
                    padding: "2px 8px",
                    borderRadius: 99,
                    pointerEvents: "none",
                }}
            >
                Kéo chuột xoay 360° · Cuộn thu phóng
            </div>
        </div>
    );
};

export default MiniBuilding3DPreview;
