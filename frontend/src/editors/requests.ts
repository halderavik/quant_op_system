import type { ProgrammingRequest, RequestExpectation } from "../api";

type Tone = "neutral" | "success" | "warn" | "danger" | "accent";

/** The badge for a request's state. */
export function requestStatus(request: ProgrammingRequest): { label: string; tone: Tone } {
  switch (request.status) {
    case "passed":
      return { label: "Built and passed", tone: "success" };
    case "failed":
      return { label: request.custom.length ? "Check failed" : "Not built", tone: "danger" };
    case "needs_input":
      return { label: "Needs your input", tone: "warn" };
    case "check_live":
      return { label: "Check on live survey", tone: "accent" };
    default:
      return { label: "Building", tone: "neutral" };
  }
}

/** One expectation in plain words: "Q12 shows an error “up to 3”". */
export function describeExpectation(item: RequestExpectation): string {
  const codes = item.codes.join(", ");
  const words = item.value ? ` “${item.value}”` : "";
  switch (item.kind) {
    case "asked":
      return `${item.question} is asked`;
    case "not_asked":
      return `${item.question} is skipped`;
    case "error":
      return `${item.question} shows an error${words}`;
    case "no_error":
      return `${item.question} shows no error`;
    case "terminated":
      return item.question ? `screened out after ${item.question}` : "screened out";
    case "completed":
      return "finishes the survey";
    case "value":
      return `${item.question} holds ${item.value}`;
    case "text":
      return `${item.question} shows${words}`;
    case "rows_shown":
      return `${item.question} shows ${codes}`;
    case "rows_hidden":
      return `${item.question} hides ${codes}`;
    case "order_first":
      return `${item.question} starts with ${codes}`;
    case "order_last":
      return `${item.question} ends with ${codes}`;
    case "order_together":
      return `${item.question} keeps ${codes} together, in that order`;
    default:
      return `${item.kind} ${item.question}`;
  }
}
