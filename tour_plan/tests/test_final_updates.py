from datetime import date, time, timedelta
from unittest.mock import patch
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from core.models import User
from tour_plan.models import TourPlan, TourDate, TimeSlot, Booking, BookingItem, Contact, StatusLog


class FinalUpdatesTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create(username='owner', email='owner@example.com', role='SUPER_ADMIN')
        self.customer = User.objects.create(username='customer', email='customer@example.com')
        self.admin = User.objects.create(username='limited', email='limited@example.com', role='ADMIN', scopes={'bookings': ['read', 'write']})
        self.tour = TourPlan.objects.create(title='Rome', description='Walk', price_adult=10)
        self.day = TourDate.objects.create(tour_plan=self.tour, date=date(2030, 1, 1))
        self.slot = TimeSlot.objects.create(tour_date=self.day, start_time=time(9), available_adults=20)

    def auth(self, user):
        self.client.force_authenticate(user)

    def book(self, **kwargs):
        self.auth(self.customer)
        payload = {'email': self.customer.email, 'whatsapp': '+12025550123', 'book_now': True,
                   'single_item': {'tour_plan': self.tour.pk, 'time_slot': self.slot.pk, 'num_adults': 2}}
        payload.update(kwargs)
        response = self.client.post(reverse('booking-list-create'), payload, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        return Booking.objects.get(pk=response.data['id'])

    def cancel(self, booking, item=None, reason='Change of plans'):
        return self.client.post(reverse('booking-cancel', args=[booking.pk]), {'item_id': item or booking.booking_items.first().pk, 'reason': reason}, format='json')

    def test_scope_denials_and_booking_read_tours_exception(self):
        booking = self.book()
        self.auth(self.admin)
        self.assertEqual(self.client.get(reverse('tour-plan-list-create')).status_code, 200)
        self.assertEqual(self.client.patch(reverse('tour-plan-detail', args=[self.tour.pk]), {'title':'bad'}, format='json').status_code, 403)
        self.assertEqual(self.client.delete(reverse('booking-detail', args=[booking.pk])).status_code, 403)
        self.auth(self.admin)
        self.assertEqual(self.client.get(reverse('blog-list-create')).status_code, 403)
        self.assertEqual(self.client.get(reverse('user-list')).status_code, 403)
        self.assertEqual(self.client.patch(reverse('company-info'), {'phone':'x'}, format='json').status_code, 403)

    def test_owner_creates_default_scopes_and_patch_sanitizes_scopes(self):
        self.auth(self.owner)
        response = self.client.post(reverse('user-list'), {'first_name':'Test','last_name':'Admin','email':'new@example.com','password':'secret','role':'SUPER_ADMIN'}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['role'], 'ADMIN')
        self.assertEqual(response.data['scopes']['tours'], ['read','write'])
        self.assertFalse(response.data['full_access'])
        self.assertNotIn('password', response.data)
        response = self.client.patch(reverse('user-details', args=[response.data['id']]), {'scopes': {'bookings':['read','fake'], 'unknown':['delete']}}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['scopes']['bookings'], ['read'])
        self.assertNotIn('unknown', response.data['scopes'])
        response = self.client.get(reverse('my-profile'))
        self.assertTrue(response.data['full_access'])
        self.assertEqual(response.data['scopes']['blogs'], ['read','write','delete'])

    def test_customer_cannot_escalate_scopes_or_role_via_profile(self):
        self.auth(self.customer)
        self.client.patch(reverse('my-profile'), {'scopes':None,'role':'SUPER_ADMIN','is_staff':True}, format='json')
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.role, 'CUSTOMER')
        self.assertFalse(self.customer.is_staff)

    def test_customer_cancel_returns_stock_once_and_records_reason_and_email(self):
        booking = self.book()
        with patch('tour_plan.rest.serializers.booking.send_booking_notification') as notify:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.cancel(booking)
            self.assertEqual(response.status_code, 200, response.data)
            notify.assert_called_once_with(booking.pk, cancellation=True)
        self.slot.refresh_from_db(); booking.refresh_from_db()
        self.assertEqual(self.slot.available_adults, 20)
        self.assertEqual(booking.status, 'cancelled')
        self.assertEqual(booking.total_price, 0)
        item = booking.booking_items.get()
        self.assertEqual(item.status, 'cancelled')
        self.assertIsNotNone(item.cancelled_at)
        self.assertEqual(StatusLog.objects.get().actor_type, 'customer')
        self.assertEqual(self.cancel(booking).status_code, 400)
        self.slot.refresh_from_db(); self.assertEqual(self.slot.available_adults, 20)

    def test_partial_customer_cancellation_leaves_other_items_reserved(self):
        booking = self.book()
        from tour_plan.inventory import create_booking_item
        create_booking_item(booking, {'tour_plan':self.tour, 'time_slot':self.slot,'num_adults':1})
        self.assertEqual(self.cancel(booking).status_code, 200)
        booking.refresh_from_db(); self.slot.refresh_from_db()
        self.assertEqual(booking.status, 'processing')
        self.assertEqual(booking.total_price, 10)
        self.assertEqual(self.slot.available_adults, 19)
        self.auth(self.owner)
        response = self.client.patch(reverse('booking-detail',args=[booking.pk]), {'status':'cancelled','cancelled_reason':'Rest cancelled'},format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.slot.refresh_from_db(); self.assertEqual(self.slot.available_adults, 20)
        self.client.delete(reverse('booking-detail',args=[booking.pk]))
        self.assertFalse(StatusLog.objects.exists())
        self.slot.refresh_from_db(); self.assertEqual(self.slot.available_adults, 20)

    def test_customer_cancel_error_cases_and_nested_history(self):
        booking = self.book()
        response = self.client.get(reverse('booking-list-create'))
        item = response.data['results'][0]['items'][0]
        self.assertEqual(item['tour_plan']['title'],'Rome')
        self.assertIn('free_cancellation', item['tour_plan'])
        for reason in ('', ' '*4, 'x'*1001):
            self.assertEqual(self.cancel(booking,reason=reason).status_code,400)
        self.assertEqual(self.cancel(booking,item=999999).status_code,400)
        self.tour.free_cancellation=False; self.tour.save()
        self.assertIn('does not offer free cancellation',str(self.cancel(booking).data))
        self.tour.free_cancellation=True; self.tour.save()
        self.day.date=timezone.now().date()-timedelta(days=1);self.day.save()
        self.assertIn('already started',str(self.cancel(booking).data))
        self.auth(self.owner)
        self.assertEqual(self.cancel(booking).status_code,404)
        self.auth(None)
        self.assertEqual(self.cancel(booking).status_code,401)

    def test_admin_reason_logs_completed_and_delete_contact(self):
        booking = self.book(); self.auth(self.owner)
        url=reverse('booking-detail',args=[booking.pk])
        self.assertEqual(self.client.patch(url,{'status':'cancelled'},format='json').status_code,400)
        self.assertEqual(self.client.patch(url,{'status':'completed'},format='json').status_code,200)
        self.client.patch(url,{'status':'completed'},format='json')
        self.assertEqual(StatusLog.objects.filter(entity_type='booking').count(),1)
        self.assertEqual(self.client.get(url).data['status_logs'][0]['to_status'],'completed')
        self.auth(self.customer)
        self.assertIn('completed booking',str(self.cancel(booking).data))
        contact=Contact.objects.create(first_name='A',last_name='B',email='a@example.com',subject='X',message='X')
        self.auth(self.owner);url=reverse('contact-details',args=[contact.pk])
        self.assertEqual(self.client.patch(url,{'status':'cancelled'},format='json').status_code,400)
        self.assertEqual(self.client.patch(url,{'status':'cancelled','cancelled_reason':'Requested'},format='json').status_code,200)
        self.assertEqual(self.client.get(url).data['status_logs'][0]['reason'],'Requested')
        self.assertEqual(self.client.delete(url).status_code,204)
        self.assertFalse(StatusLog.objects.filter(entity_type='contact').exists())

    def test_paused_and_sold_out_inventory_is_unbookable(self):
        self.auth(self.owner)
        url=reverse('time-slot-detail',args=[self.day.pk,self.slot.pk])
        self.assertEqual(self.client.patch(url,{'sold_out':True},format='json').status_code,200)
        self.auth(None)
        self.assertTrue(self.client.get(reverse('time-slot-list-create',args=[self.day.pk])).data['results'][0]['sold_out'])
        response=self.client.post(reverse('cart-item-list-create'),{'tour_plan':self.tour.pk,'time_slot':self.slot.pk,'num_adults':1},format='json')
        self.assertEqual(response.data,{'time_slot':['This time is no longer available.']})
        self.auth(self.owner)
        self.client.patch(reverse('tour-date-detail',args=[self.tour.pk,self.day.pk]),{'is_active':False},format='json')
        self.auth(None)
        self.assertEqual(self.client.get(reverse('tour-date-list-create',args=[self.tour.pk])).data['count'],0)
        self.auth(self.owner)
        self.assertEqual(self.client.get(reverse('tour-date-list-create',args=[self.tour.pk])).data['count'],1)

    def test_bulk_dates_sunday_mapping_skip_overwrite_and_limits(self):
        self.auth(self.owner)
        url=reverse('tour-date-bulk',args=[self.tour.pk])
        data={'date_from':'2030-01-06','date_to':'2030-01-12','weekdays':[0],'times':['11:30'],'available_adults':20}
        response=self.client.post(url,data,format='json')
        self.assertEqual(response.status_code,201,response.data)
        self.assertEqual(response.data['dates_total'],1)
        self.assertEqual(response.data['times_created'],1)
        response=self.client.post(url,data,format='json');self.assertEqual(response.data['times_skipped'],1)
        response=self.client.post(url,{**data,'overwrite':True,'available_adults':8},format='json')
        self.assertEqual(response.data['times_updated'],1)
        for bad in ({'date_to':'2032-01-01'}, {'times':['25:00']}, {'times':[]}, {'weekdays':[]}, {'weekdays':[7]}):
            self.assertEqual(self.client.post(url,{**data,**bad},format='json').status_code,400)

    def test_optional_tour_contacts_lists_and_phone_validation(self):
        self.auth(self.owner)
        values = dict.fromkeys(('highlights','includes','excludes','know_before_you_go','not_suitable_for','not_allowed'), [])
        values.update(contact_person_name='', contact_person_whatsapp='', contact_person_email='')
        response = self.client.patch(reverse('tour-plan-detail',args=[self.tour.pk]),values,format='json')
        self.assertEqual(response.status_code,200,response.data)
        response = self.client.patch(reverse('tour-plan-detail',args=[self.tour.pk]),{'contact_person_whatsapp':'bad'},format='json')
        self.assertEqual(response.status_code,400)

    def test_date_and_time_pause_reject_cart_update_and_checkout(self):
        response=self.client.post(reverse('cart-item-list-create'),{'tour_plan':self.tour.pk,'time_slot':self.slot.pk,'num_adults':2},format='json')
        self.assertEqual(response.status_code,201,response.data)
        cart_id=response.data['id']
        self.day.is_active=False;self.day.save()
        self.assertEqual(self.client.patch(reverse('cart-item-detail',args=[cart_id]),{'num_adults':1},format='json').status_code,400)
        self.auth(self.customer)
        response=self.client.post(reverse('booking-list-create'),{'email':self.customer.email,'whatsapp':'+12025550123','cart_item_ids':[cart_id]},format='json')
        self.assertEqual(response.status_code,400,response.data)
        self.slot.refresh_from_db();self.assertEqual(self.slot.available_adults,18)

    def test_cancellation_respects_rome_local_start_time(self):
        booking=self.book()
        from datetime import datetime, timezone as tz
        with patch('tour_plan.cancellation.timezone.now',return_value=datetime(2030,1,1,8,tzinfo=tz.utc)):
            self.assertIn('already started',str(self.cancel(booking).data))

    def test_empty_scopes_deny_every_panel_topic_action(self):
        self.admin.scopes={};self.admin.save();self.auth(self.admin)
        routes=[reverse('tour-plan-list-create'), reverse('booking-list-create'), reverse('contact-list'), reverse('blog-list-create')]
        for route in routes:
            self.assertEqual(self.client.get(route).status_code,403,route)
            self.assertEqual(self.client.post(route,{},format='json').status_code,403,route)
        for route in (reverse('booking-detail',args=[999]),reverse('contact-details',args=[999]),reverse('tour-plan-detail',args=[999])):
            self.assertEqual(self.client.delete(route).status_code,403,route)
