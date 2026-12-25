export type User = { email: string; role: "customer" | "organizer" };

export type EventInfo = { id: number; name: string; venue: string; starts_at: string; timezone: string };
export type RowInfo = { label: string; seats: number };
export type SectionInfo = { id: number; name: string; price: number; rows: RowInfo[] };
export type EventLayout = EventInfo & { max_seats: number; hold_seconds: number; sections: SectionInfo[] };

export type Violation = { rule: string; seats: string[]; message: string };

/** All amounts are integer poisha. */
export type Price = {
  gross: number;
  early_bird: number;
  subtotal: number;
  discount: number;
  service_fee: number;
  vat: number;
  payable: number;
  discount_code: string | null;
  discount_name: string | null;
  coupon_result: string;
};
export type Quote = { price: Price; violations: Violation[]; taken: string[] };

export type BookingStatus = "held" | "expired" | "released" | "paid" | "cancelled" | "refund_due";
export type BookingSeat = {
  id: string;
  section: string;
  price: number;
  early_bird: number;
  net_price: number;
  cancelled: boolean;
  refund: number | null;
  refund_if_cancelled: number | null;
  ticket: string | null;
};
export type Booking = {
  reference: string;
  event: EventInfo;
  status: BookingStatus;
  held_at: string;
  hold_expires_at: number;
  paid_at: string | null;
  coupon: string;
  price: Price;
  payment_status: string | null;
  awaiting_payment: boolean;
  refund_percent: number;
  seats: BookingSeat[];
};
