from django.db import migrations

CREATE = """
CREATE FUNCTION check_booking_transition() RETURNS trigger AS $$
BEGIN
    IF NEW.status = OLD.status OR (OLD.status || '>' || NEW.status) IN (
        'held>paid', 'held>expired', 'held>released', 'held>refund_due',
        'expired>paid', 'expired>refund_due',
        'released>refund_due',
        'paid>cancelled'
    ) THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'illegal booking transition % > %', OLD.status, NEW.status USING ERRCODE = 'check_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER booking_transition BEFORE UPDATE OF status ON ticketing_booking
    FOR EACH ROW EXECUTE FUNCTION check_booking_transition();

CREATE FUNCTION refuse_delete() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'rows of % are never deleted', TG_TABLE_NAME USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER webhook_event_keep BEFORE DELETE ON ticketing_webhookevent
    FOR EACH ROW EXECUTE FUNCTION refuse_delete();
CREATE TRIGGER webhook_delivery_keep BEFORE DELETE ON ticketing_webhookdelivery
    FOR EACH ROW EXECUTE FUNCTION refuse_delete();
"""

DROP = """
DROP TRIGGER webhook_delivery_keep ON ticketing_webhookdelivery;
DROP TRIGGER webhook_event_keep ON ticketing_webhookevent;
DROP FUNCTION refuse_delete();
DROP TRIGGER booking_transition ON ticketing_booking;
DROP FUNCTION check_booking_transition();
"""


class Migration(migrations.Migration):
    dependencies = [("ticketing", "0001_initial")]
    operations = [migrations.RunSQL(CREATE, DROP)]
