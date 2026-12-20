export class ApiError extends Error {
  constructor(message, status = 0) {
    super(message);
    this.status = status;
  }
}

export const errorMessage = (err) =>
  err?.response?.data?.detail
    ? typeof err.response.data.detail === "string"
      ? err.response.data.detail
      : "Please check the highlighted fields."
    : err?.message || "Something went wrong. Please try again.";
