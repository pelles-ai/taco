import {useState} from 'react';

/** What a visitor gives to a coding agent. The file it names is static/SKILL.md. */
export const PROMPT = 'Read https://taco-protocol.com/SKILL.md and put my agent on the job with TACO.';

export default function AgentPrompt() {
  const [state, setState] = useState('');
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(PROMPT);
      setState('done');
      setTimeout(() => setState(''), 2500);
    } catch {
      setState('failed');
    }
  };
  return (
    <div className="prompt">
      <p className="prompt__text">{PROMPT}</p>
      <button type="button" className="btn btn--primary prompt__copy" onClick={copy}>
        {state === 'done' ? 'Copied' : 'Copy prompt'}
      </button>
      <p className="prompt__hint" aria-live="polite">
        {state === 'done'
          ? 'Now paste it into your coding agent.'
          : state === 'failed'
            ? 'Your browser blocked copying. Select the text above instead.'
            : 'Paste it into Claude Code, Codex, Cursor or another coding agent.'}
      </p>
    </div>
  );
}
