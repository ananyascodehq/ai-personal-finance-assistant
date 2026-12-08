import { createRoot } from "react-dom/client";
import { ReceiptWorkflow } from "./ReceiptWorkflow.jsx";
import "./main.css";

createRoot(document.getElementById("root")).render(
  <main className="receipt-page">
    <h1>Receipt processing</h1>
    <ReceiptWorkflow />
  </main>,
);
