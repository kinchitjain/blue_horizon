-- seed.sql
-- Seeds initial rooms and hotel documents.

INSERT INTO rooms (room_number, room_type, floor, capacity, price_per_night, amenities, description)
VALUES
  ('101', 'standard',  1, 2,  199.00, ARRAY['WiFi','TV','Mini-bar'],
    'Comfortable standard room with city view'),
  ('201', 'deluxe',    2, 2,  349.00, ARRAY['WiFi','TV','Mini-bar','Bathtub','Balcony'],
    'Spacious deluxe room with partial ocean view'),
  ('301', 'deluxe',    3, 3,  399.00, ARRAY['WiFi','TV','Mini-bar','Bathtub','Balcony'],
    'Corner deluxe room with panoramic views'),
  ('401', 'suite',     4, 4,  699.00, ARRAY['WiFi','TV','Mini-bar','Jacuzzi','Living Room','Butler'],
    'Elegant suite with separate living area and ocean view'),
  ('501', 'penthouse', 5, 6, 1499.00, ARRAY['WiFi','TV','Kitchen','Jacuzzi','Pool','Butler','Gym'],
    'Exclusive penthouse with private pool and 360° views')
ON CONFLICT (room_number) DO NOTHING;

INSERT INTO hotel_documents (category, title, content, source) VALUES
  ('faq', 'Check-in and Check-out Times',
   'Check-in is available from 3:00 PM. Early check-in from 12:00 PM may be available upon request subject to availability. Standard check-out is at 12:00 PM. Late check-out until 3:00 PM can be arranged for an additional fee.',
   'hotel_policy_v2'),
  ('faq', 'Cancellation Policy',
   'Free cancellation is available up to 48 hours before check-in. Cancellations within 48 hours will incur a one-night charge. No-shows will be charged the full reservation amount.',
   'hotel_policy_v2'),
  ('amenities', 'Spa and Wellness',
   'The Blue Horizon Spa is open daily from 8:00 AM to 9:00 PM. We offer a full range of treatments including massages, facials, and body wraps. The wellness center includes a heated indoor pool, sauna, steam room, and state-of-the-art gym.',
   'amenities_guide'),
  ('amenities', 'Dining Options',
   'Azure Restaurant serves international cuisine daily for breakfast (7–10:30 AM), lunch (12–2:30 PM), and dinner (7–10:30 PM). The Horizon Lounge Bar is open from 11 AM to midnight with light snacks and craft cocktails. In-room dining is available 24/7.',
   'amenities_guide'),
  ('policies', 'Pet Policy',
   'We welcome pets under 10kg. A non-refundable pet fee of $50 per stay applies. Pets are not allowed in dining areas or the spa. Please inform us in advance when booking.',
   'hotel_policy_v2'),
  ('services', 'Concierge Services',
   'Our concierge team is available 24/7 to assist with restaurant reservations, tour bookings, airport transfers, dry cleaning, and any special arrangements for your stay.',
   'services_guide')
ON CONFLICT DO NOTHING;
