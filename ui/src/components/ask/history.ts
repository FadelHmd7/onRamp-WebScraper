import type { AskAnswer, AskTurn } from "../../api";

/** Earlier exchanges sent with a question, for reading a follow-up. */
export const HISTORY_TURNS = 3;

interface AnsweredTurn {
  question: string;
  status: string;
  answer?: AskAnswer;
}

/** The last answered exchanges, as the API takes them (each question as it was read). */
export function historyOf(turns: AnsweredTurn[]): AskTurn[] {
  return turns
    .filter((t) => t.status === "done" && t.answer)
    .slice(-HISTORY_TURNS)
    .map((t) => ({
      question: (t.answer!.question || t.question).slice(0, 500),
      answer: t.answer!.answer.slice(0, 4000),
    }));
}
