import { bdt, money } from "../format";
import type { Price } from "../types";

export function couponMessage(price: Price, coupon: string): string | null {
  switch (price.coupon_result) {
    case "applied":
      return `${coupon} is applied.`;
    case "unknown":
      return `We do not know the coupon ${coupon}. You can still book without it.`;
    case "expired":
      return `${coupon} has expired.`;
    case "too_few_seats":
      return `${coupon} needs more seats.`;
    case "subtotal_too_low":
      return `The subtotal is too low for ${coupon}.`;
    case "other_discount_better":
      return `Your ${price.discount_name ?? "other"} discount is at least as good as ${coupon}, so we used that one.`;
    default:
      return null;
  }
}

export function PriceBreakdown({ price }: { price: Price }) {
  const off = (value: number) => (value ? `−${money(value)}` : money(0));
  return (
    <dl className="breakdown">
      <div>
        <dt>Gross</dt>
        <dd>{money(price.gross)}</dd>
      </div>
      <div>
        <dt>Early bird</dt>
        <dd>{off(price.early_bird)}</dd>
      </div>
      <div>
        <dt>Discount{price.discount_name && <small> {price.discount_name}</small>}</dt>
        <dd>{off(price.discount)}</dd>
      </div>
      <div>
        <dt>Service fee</dt>
        <dd>{money(price.service_fee)}</dd>
      </div>
      <div>
        <dt>VAT</dt>
        <dd>{money(price.vat)}</dd>
      </div>
      <div className="total">
        <dt>Payable</dt>
        <dd>{bdt(price.payable)}</dd>
      </div>
    </dl>
  );
}
