/**
 * A fingerprint as a pattern. One changed bit in a file changes about half of all the bands, so a copy that no
 * longer matches its neighbours stands out without anyone reading 64 characters.
 */
export function Bands({ digest, changed = false }: { digest: string; changed?: boolean }) {
  return (
    <svg
      className={changed ? "bands changed" : "bands"}
      viewBox="0 0 64 1"
      preserveAspectRatio="none"
      shapeRendering="crispEdges"
      aria-hidden
    >
      {Array.from(digest, (character, index) => {
        const value = Number.parseInt(character, 16) / 15;
        return (
          <rect
            key={index}
            x={index}
            width={0.35 + 0.65 * value}
            height={1}
            fill="currentColor"
            fillOpacity={0.12 + 0.88 * value ** 1.4}
          />
        );
      })}
    </svg>
  );
}
