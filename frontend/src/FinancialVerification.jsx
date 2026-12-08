import { Fragment, useId } from "react";

const STATUS_LABELS = {
  consistent: "Consistent",
  mismatch: "Mismatch",
  inconclusive: "Inconclusive",
};
const METHOD_LABELS = {
  tax_inclusive: "Tax-inclusive subtotal",
  tax_exclusive: "Tax-exclusive subtotal",
  no_tax: "No tax charged",
};

export function FinancialVerification({ result, originalEdited }) {
  const heading = useId();
  if (!result) return null;

  const { status, currency, components, method, explanation, warnings } = result;
  const summary = [
    ["OCR payable amount", result.payable_amount],
    ["Calculated payable amount", result.expected_amount],
    ["Difference (OCR minus calculated)", result.difference],
    ["Tolerance", result.tolerance],
  ].filter(([, value]) => value != null);

  return (
    <section className="receipt-verification" aria-labelledby={heading}>
      <h3 id={heading}>Financial consistency verification</h3>
      <p className={`receipt-verification-status ${status}`}>
        <strong>{STATUS_LABELS[status]}</strong>
        {currency ? ` · Original OCR currency ${currency}` : " · Original OCR currency unresolved"}
      </p>
      {originalEdited && <p role="status">Original amount or currency edited. This result describes the original OCR extraction.</p>}
      <p>{explanation}</p>
      {method && <p>{METHOD_LABELS[method]}</p>}
      {(components.length > 0 || summary.length > 0) && (
        <dl className="receipt-verification-amounts">
          {components.map(({ label, amount, currency: componentCurrency }) => (
            <Fragment key={label}>
              <dt>{label}</dt>
              <dd>{componentCurrency ? `${componentCurrency} ` : ""}{amount}</dd>
            </Fragment>
          ))}
          {summary.map(([label, value]) => (
            <Fragment key={label}>
              <dt>{label}</dt>
              <dd>{currency ? `${currency} ` : ""}{value}</dd>
            </Fragment>
          ))}
        </dl>
      )}
      {warnings.length > 0 && (
        <ul className="receipt-verification-notes">
          {warnings.map((warning) => <li key={warning}>{warning}</li>)}
        </ul>
      )}
    </section>
  );
}
