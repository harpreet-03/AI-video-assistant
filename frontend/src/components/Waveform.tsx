import { useEffect, useRef } from "react";
import { motion, useScroll, useTransform } from "framer-motion";

/**
 * The signature element of the page. A live-looking audio waveform that,
 * as the user scrolls past the hero, morphs from raw bars into a resolved
 * line of text — visually enacting what the product does (turns audio into
 * words you can read). This is the one bold motion moment; everything else
 * on the page stays quiet by comparison.
 */
export default function Waveform({ containerRef }: { containerRef: React.RefObject<HTMLElement | null> }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const barsRef = useRef<number[]>([]);
  const animRef = useRef<number>(0);

  const { scrollYProgress } = useScroll({
    target: containerRef,
    offset: ["start start", "end start"],
  });

  const resolveProgress = useTransform(scrollYProgress, [0, 0.9], [0, 1]);
  const textOpacity = useTransform(scrollYProgress, [0.55, 0.85], [0, 1]);
  const barsOpacity = useTransform(scrollYProgress, [0.5, 0.85], [1, 0]);

  useEffect(() => {
    const BAR_COUNT = 72;
    barsRef.current = Array.from({ length: BAR_COUNT }, () => Math.random());

    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let t = 0;

    const draw = () => {
      const dpr = window.devicePixelRatio || 1;
      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      if (canvas.width !== width * dpr || canvas.height !== height * dpr) {
        canvas.width = width * dpr;
        canvas.height = height * dpr;
        ctx.scale(dpr, dpr);
      }
      ctx.clearRect(0, 0, width, height);

      const resolve = resolveProgress.get();
      const barCount = barsRef.current.length;
      const gap = 4;
      const barWidth = (width - gap * (barCount - 1)) / barCount;

      for (let i = 0; i < barCount; i++) {
        const ambient = Math.sin(t * 0.04 + i * 0.5) * 0.5 + 0.5;
        const base = barsRef.current[i] * 0.7 + ambient * 0.3;
        // as resolve -> 1, bars flatten toward a calm resting line (settled, "understood")
        const settled = 0.12 + Math.sin(i * 0.35) * 0.04;
        const amplitude = base * (1 - resolve) + settled * resolve;
        const barHeight = Math.max(3, amplitude * height * 0.8);

        const x = i * (barWidth + gap);
        const y = (height - barHeight) / 2;

        const hue = i / barCount;
        ctx.fillStyle = hue < 0.5 ? "#C97A3D" : "#9C4A2E";
        ctx.globalAlpha = 0.55 + base * 0.45;
        ctx.beginPath();
        if (ctx.roundRect) {
          ctx.roundRect(x, y, barWidth, barHeight, barWidth / 2);
        } else {
          ctx.rect(x, y, barWidth, barHeight);
        }
        ctx.fill();
      }
      ctx.globalAlpha = 1;

      t += 1;
      animRef.current = requestAnimationFrame(draw);
    };

    animRef.current = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(animRef.current);
  }, [resolveProgress]);

  return (
    <div className="relative w-full h-40 md:h-52">
      <motion.canvas
        ref={canvasRef}
        style={{ opacity: barsOpacity }}
        className="absolute inset-0 w-full h-full"
        aria-hidden="true"
      />
      <motion.p
        style={{ opacity: textOpacity }}
        className="absolute inset-0 flex items-center justify-center text-center font-mono text-sm md:text-base text-paper/70 px-6"
        aria-hidden="true"
      >
        "...so the front-end team owns the migration, and we revisit scope next Tuesday."
      </motion.p>
    </div>
  );
}