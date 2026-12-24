/** Play, pause, replay and a scrubber with a mark at every round. */
export default function Transport({clock, end, marks = [], label}) {
  const {t, playing, done} = clock;
  const action = playing ? 'Pause' : done ? 'Replay' : 'Play';
  const press = playing ? clock.pause : done ? clock.restart : clock.play;
  return (
    <div className="transport">
      <button type="button" className="transport__button" onClick={press} aria-label={`${action} ${label}`}>
        <svg viewBox="0 0 16 16" aria-hidden="true">
          {playing ? (
            <path d="M4 2.5h3v11H4zM9 2.5h3v11H9z" />
          ) : done ? (
            <path d="M8 2.2a5.8 5.8 0 1 0 5.6 7.3h-2A3.9 3.9 0 1 1 8 4.1c1 0 2 .4 2.7 1.1L8.6 7.3H14V1.9l-1.9 1.9A5.8 5.8 0 0 0 8 2.2z" />
          ) : (
            <path d="M4 2l9.5 6L4 14z" />
          )}
        </svg>
      </button>
      <div className="transport__track">
        <input
          type="range"
          min="0"
          max={end}
          step="0.01"
          value={Math.min(t, end)}
          aria-label={`Position in ${label}`}
          aria-valuetext={`${t.toFixed(1)} of ${end.toFixed(1)} seconds`}
          style={{'--at': `${(Math.min(t, end) / end) * 100}%`}}
          onChange={(e) => {
            clock.pause();
            clock.seek(Number(e.target.value));
          }}
        />
        {marks.map((m) => (
          <span key={m} className="transport__mark" style={{left: `${(m / end) * 100}%`}} aria-hidden="true" />
        ))}
      </div>
    </div>
  );
}
