// Pi extension for grade.py: makes an OpenAI model answer in the JSON schema in GRADE_SCHEMA.
export default (pi: any) => {
  pi.on("before_provider_request", (event: any) => ({
    ...event.payload,
    text: { ...event.payload.text, format: { type: "json_schema", name: "verdict", strict: true, schema: JSON.parse(process.env.GRADE_SCHEMA!) } },
  }));
};
