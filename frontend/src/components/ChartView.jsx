import { useState } from "react";
import {
  Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { formatCompact, formatValue, isNumber, prettyColumnName } from "../utils/format";
import "./ChartView.css";

// Fixed, colour-blind-checked order: series 1 is always blue, 2 orange, 3 aqua...
// Never cycled - the backend sends at most 3 series and a pie has at most 6 slices.
const SERIES_COLORS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300"];
const GRID_COLOR = "#e6e9ef";
const AXIS_COLOR = "#5b6577";
const MAX_PIE_SLICES = 6;
const LONG_LABEL = 12;            // category labels longer than this -> horizontal bars

const TYPE_LABELS = { bar: "Bar", line: "Line", pie: "Pie" };

/**
 * Draws the query result as a chart.
 *
 * The backend picks the chart type from the shape of the data
 * (backend/app/chart.py); this component draws it, and lets the presenter
 * switch to another type that also fits the data.
 *
 * Props: chart ({type, x, y}), columns, rows
 */
export default function ChartView({ chart, columns, rows }) {
  const [type, setType] = useState(chart.type);

  if (chart.type === "none" || !chart.x || chart.y.length === 0) {
    return (
      <p className="placeholder">
        No chart fits this result. A chart needs a category or time column plus at least one
        numeric column, and 2 or more rows. The Result tab shows the data as a table.
      </p>
    );
  }

  const xIndex = columns.indexOf(chart.x);
  const yIndexes = chart.y.map((name) => columns.indexOf(name));
  const data = rows.map((row) => {
    const point = { [chart.x]: row[xIndex] };
    chart.y.forEach((name, i) => { point[name] = row[yIndexes[i]]; });
    return point;
  });

  const pieAllowed = chart.y.length === 1 && rows.length <= MAX_PIE_SLICES
    && data.every((d) => isNumber(d[chart.y[0]]) && d[chart.y[0]] >= 0);
  const types = ["bar", "line", ...(pieAllowed ? ["pie"] : [])];
  const active = types.includes(type) ? type : "bar";

  const title = `${chart.y.map(prettyColumnName).join(", ")} by ${prettyColumnName(chart.x)}`;

  return (
    <div className="chart-view">
      <div className="chart-view__toolbar">
        <h3 className="chart-view__title">{title}</h3>
        <div className="chart-view__types" role="group" aria-label="Chart type">
          {types.map((t) => (
            <button
              key={t}
              className={`chart-view__type ${active === t ? "chart-view__type--active" : ""}`}
              aria-pressed={active === t}
              onClick={() => setType(t)}
            >
              {TYPE_LABELS[t]}{t === chart.type ? " (suggested)" : ""}
            </button>
          ))}
        </div>
      </div>

      {active === "bar" && <BarView data={data} x={chart.x} y={chart.y} />}
      {active === "line" && <LineView data={data} x={chart.x} y={chart.y} />}
      {active === "pie" && <PieView data={data} x={chart.x} y={chart.y[0]} />}
    </div>
  );
}

// ---------------------------------------------------------------------
// Shared pieces
// ---------------------------------------------------------------------

/** "2026-03-15T00:00:00" -> "2026-03-15"; everything else as text. */
function formatCategory(value) {
  return typeof value === "string" ? value.replace(/T00:00:00$/, "") : String(value ?? "—");
}

const axisProps = {
  stroke: AXIS_COLOR,
  tick: { fill: AXIS_COLOR, fontSize: 14 },
  tickLine: false,
};

function ChartTooltip({ active, payload, label, x }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="chart-tooltip">
      <div className="chart-tooltip__label">{prettyColumnName(x)}: {formatCategory(label ?? payload[0].name)}</div>
      {payload.map((entry) => (
        <div key={entry.dataKey} className="chart-tooltip__row">
          <span className="chart-tooltip__swatch" style={{ background: entry.color || entry.payload.fill }} />
          <span>{prettyColumnName(String(entry.dataKey))}</span>
          <strong>{formatValue(entry.value, String(entry.dataKey))}</strong>
        </div>
      ))}
    </div>
  );
}

/** A legend only when there are 2+ series; with one, the title already names it. */
function SeriesLegend({ y }) {
  return y.length > 1 ? <Legend formatter={(name) => prettyColumnName(name)} /> : null;
}

// ---------------------------------------------------------------------
// Chart types
// ---------------------------------------------------------------------

function BarView({ data, x, y }) {
  // Long category names (restaurant names...) don't fit under vertical bars: lay the bars on their side.
  const horizontal = data.some((d) => formatCategory(d[x]).length > LONG_LABEL);
  const height = horizontal ? Math.max(320, data.length * 36 * y.length + 80) : 420;

  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} layout={horizontal ? "vertical" : "horizontal"}
                margin={{ top: 8, right: 24, bottom: 8, left: 8 }} barCategoryGap="20%" barGap={2}>
        <CartesianGrid stroke={GRID_COLOR} vertical={horizontal} horizontal={!horizontal} />
        {horizontal ? (
          <>
            <XAxis type="number" tickFormatter={formatCompact} {...axisProps} />
            <YAxis type="category" dataKey={x} width={190} tickFormatter={formatCategory} interval={0} {...axisProps} />
          </>
        ) : (
          <>
            <XAxis dataKey={x} tickFormatter={formatCategory} {...axisProps} />
            <YAxis tickFormatter={formatCompact} width={64} {...axisProps} />
          </>
        )}
        <Tooltip content={<ChartTooltip x={x} />} cursor={{ fill: "rgba(20, 30, 50, 0.05)" }} />
        <SeriesLegend y={y} />
        {y.map((name, i) => (
          <Bar key={name} dataKey={name} fill={SERIES_COLORS[i]} maxBarSize={48}
               radius={horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0]} isAnimationActive={false} />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}

function LineView({ data, x, y }) {
  const showDots = data.length <= 31;
  return (
    <ResponsiveContainer width="100%" height={420}>
      <LineChart data={data} margin={{ top: 8, right: 24, bottom: 8, left: 8 }}>
        <CartesianGrid stroke={GRID_COLOR} vertical={false} />
        <XAxis dataKey={x} tickFormatter={formatCategory} {...axisProps} />
        <YAxis tickFormatter={formatCompact} width={64} {...axisProps} />
        <Tooltip content={<ChartTooltip x={x} />} cursor={{ stroke: AXIS_COLOR, strokeDasharray: "4 4" }} />
        <SeriesLegend y={y} />
        {y.map((name, i) => (
          <Line key={name} type="monotone" dataKey={name} stroke={SERIES_COLORS[i]} strokeWidth={2}
                dot={showDots ? { r: 4, strokeWidth: 2, stroke: "#fff", fill: SERIES_COLORS[i] } : false}
                activeDot={{ r: 6, strokeWidth: 2, stroke: "#fff" }} isAnimationActive={false} />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}

function PieView({ data, x, y }) {
  const total = data.reduce((sum, d) => sum + d[y], 0);
  const label = ({ payload, value }) =>
    `${formatCategory(payload[x])} · ${total ? Math.round((value / total) * 100) : 0}%`;

  return (
    <ResponsiveContainer width="100%" height={420}>
      <PieChart>
        <Tooltip content={<ChartTooltip x={x} />} />
        {/* The white 2px stroke separates neighbouring slices. */}
        <Pie data={data} dataKey={y} nameKey={x} outerRadius="70%" innerRadius="40%"
             stroke="#fff" strokeWidth={2} label={label} isAnimationActive={false}>
          {data.map((d, i) => <Cell key={String(d[x])} fill={SERIES_COLORS[i]} />)}
        </Pie>
      </PieChart>
    </ResponsiveContainer>
  );
}
