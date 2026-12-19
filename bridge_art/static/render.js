// The same physical dimensions as portrait.render: 150/140 mm, 0.30 mm strands.
export async function render(pins, edges, outline) {
  const canvas = new OffscreenCanvas(1920, 1920),
    ctx = canvas.getContext("2d");
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  const scale = (canvas.width / 1040) * 6;
  ctx.translate(canvas.width / 2, canvas.height / 2);
  ctx.scale(scale, scale);
  ctx.fillStyle = "#102c47";
  ctx.beginPath();
  ctx.arc(0, -77.5, 5.5, 0, 2 * Math.PI);
  ctx.fill();
  ctx.beginPath();
  outline.forEach(([x, y], i) => (i ? ctx.lineTo(x, -y) : ctx.moveTo(x, -y)));
  ctx.closePath();
  ctx.fill();
  ctx.beginPath();
  ctx.arc(0, 0, 75, 0, 2 * Math.PI);
  ctx.fill();
  ctx.fillStyle = "#fff";
  ctx.beginPath();
  ctx.arc(0, 0, 70, 0, 2 * Math.PI);
  ctx.fill();
  ctx.beginPath();
  ctx.arc(0, -77.5, 2.5, 0, 2 * Math.PI);
  ctx.fill();
  ctx.strokeStyle = "#111";
  ctx.lineWidth = 0.3;
  ctx.lineCap = "butt";
  // Separate strokes preserve opacity at crossings when the preview is reduced.
  for (const [a, b] of edges) {
    ctx.beginPath();
    ctx.moveTo(pins[a][0] * 70, pins[a][1] * 70);
    ctx.lineTo(pins[b][0] * 70, pins[b][1] * 70);
    ctx.stroke();
  }
  const preview = new OffscreenCanvas(960, 960),
    output = preview.getContext("2d");
  output.drawImage(canvas, 0, 0, 960, 960);
  return preview.convertToBlob({ type: "image/png" });
}
